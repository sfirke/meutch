"""Integration tests for authentication routes."""

import re
import time
from datetime import UTC, date, datetime, timedelta
from unittest.mock import patch

import pytest

from app import db, limiter
from app.forms_auth import issue_registration_started_token
from app.models import User
from conftest import TEST_PASSWORD, login_user
from tests.factories import CircleFactory, ItemFactory, LoanRequestFactory, UserFactory

# Values a browser would follow to another site; none is a plain path on this one.
OFF_SITE_NEXT_VALUES = [
    "https://evil.com",
    "//evil.com",
    "/\\evil.com",
    "\\\\evil.com",
    "////evil.com",
    "https:evil.com",
    "/\t/evil.com",
]


class TestAuthenticationRoutes:
    """Test authentication routes."""

    def test_login_page(self, client):
        """Test login page loads correctly."""
        response = client.get("/login")
        assert response.status_code == 200
        assert b"Log in" in response.data

    def test_login_valid_credentials(self, client, app, auth_user):
        """Test login with valid credentials."""
        with app.app_context():
            user = auth_user()  # Call the function to get fresh user
            response = client.post(
                "/login",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            assert b"Circles" in response.data
            assert b"Find circles" in response.data

    @pytest.mark.filterwarnings("ignore::DeprecationWarning:flask_login")
    def test_login_with_remember_device_sets_cookie(self, client, app, auth_user):
        """Test login with remember_device sets remember cookie."""
        with app.app_context():
            user = auth_user()
            response = client.post(
                "/login",
                data={"email": user.email, "password": TEST_PASSWORD, "remember_device": "y"},
                follow_redirects=False,
            )

            assert response.status_code == 302
            set_cookie_headers = response.headers.getlist("Set-Cookie")
            assert any("remember_token=" in header for header in set_cookie_headers)

    def test_login_without_remember_device_no_remember_cookie(self, client, app, auth_user):
        """Test login without remember_device does not set remember cookie."""
        with app.app_context():
            user = auth_user()
            response = client.post(
                "/login",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=False,
            )

            assert response.status_code == 302
            set_cookie_headers = response.headers.getlist("Set-Cookie")
            assert not any("remember_token=" in header for header in set_cookie_headers)

    def test_login_invalid_credentials(self, client, app, auth_user):
        """Test login with invalid credentials."""
        with app.app_context():
            user = auth_user()  # Call the function to get fresh user
            response = client.post(
                "/login", data={"email": user.email, "password": "wrongpassword"}
            )

            assert response.status_code == 200
            assert b"Invalid email or password" in response.data

    def test_login_nonexistent_user(self, client):
        """Test login with nonexistent user."""
        response = client.post(
            "/login", data={"email": "nonexistent@example.com", "password": "password"}
        )

        assert response.status_code == 200
        assert b"Invalid email or password" in response.data

    def test_login_unconfirmed_email(self, client, app):
        """Test login with unconfirmed email redirects to guidance page."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)

            response = client.post(
                "/login",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=False,
            )

            assert response.status_code == 302
            assert "/resend-confirmation" in response.location

    def test_login_unconfirmed_email_prefills_confirmation_guidance(self, client, app):
        """Test login with unconfirmed email lands on guidance with resend open."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)

            response = client.post(
                "/login",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            assert b"Confirm your email to keep going" in response.data
            assert user.email.encode() in response.data
            assert b'class="collapse show" id="resend-confirmation-panel"' in response.data

    def test_logout(self, client, app, auth_user):
        """Test logout functionality."""
        with app.app_context():
            user = auth_user()  # Call the function to get fresh user
            # First login
            login_user(client, user.email)

            # Then logout
            response = client.get("/logout", follow_redirects=True)
            assert response.status_code == 200
            # Just verify we're redirected to main page (landing page for anonymous)
            assert b"from a neighbor was as easy as buying from Amazon?" in response.data

    def test_register_page(self, client):
        """Test registration page loads correctly."""
        response = client.get("/register")
        assert response.status_code == 200
        assert b"Sign up" in response.data
        assert b"Email updates" in response.data
        assert b"digest-none-warning" in response.data

    def test_register_page_form_action_preserves_next(self, client):
        """The register form's action URL must include ?next so the parameter
        survives the GET → POST round-trip. Without this, ?next is present on
        the page load but silently dropped when the form is submitted."""
        response = client.get("/register?next=/share/giveaway/abc123")
        assert response.status_code == 200
        # The form action must carry ?next so the POST lands on
        # /register?next=... (matching the login template pattern).
        assert (
            b'action="/register?next=%2Fshare%2Fgiveaway%2Fabc123"' in response.data
            or b'action="/register?next=/share/giveaway/abc123"' in response.data
        )
        assert b'id="location-info"' in response.data

    def test_register_valid_data_with_address(self, client, app):
        """Test registration with valid data using address input."""
        with app.app_context():
            with patch("app.utils.geocoding.geocode_address", return_value=(40.7128, -74.0060)):
                response = client.post(
                    "/register",
                    data={
                        "email": "newuser@example.com",
                        "first_name": "New",
                        "last_name": "User",
                        "location_method": "address",
                        "street": "123 New St",
                        "city": "New City",
                        "state": "NC",
                        "zip_code": "12345",
                        "country": "United States of America",
                        "password": "newpassword123",
                        "confirm_password": "newpassword123",
                        "age_confirm": True,
                    },
                    follow_redirects=True,
                )

                assert response.status_code == 200
                assert b"Check your email" in response.data

                # Verify user was created with coordinates
                user = User.query.filter_by(email="newuser@example.com").first()
                assert user is not None
                assert user.email_confirmed is False  # Should require confirmation
                assert user.latitude == 40.7128
                assert user.longitude == -74.0060

    def test_register_valid_data_with_coordinates(self, client, app):
        """Test registration with valid data using direct coordinates."""
        with app.app_context():
            response = client.post(
                "/register",
                data={
                    "email": "coorduser@example.com",
                    "first_name": "Coord",
                    "last_name": "User",
                    "location_method": "coordinates",
                    "latitude": "34.0522",
                    "longitude": "-118.2437",
                    "password": "coordpassword123",
                    "confirm_password": "coordpassword123",
                    "age_confirm": True,
                },
                follow_redirects=True,
            )

            assert response.status_code == 200
            assert b"Check your email" in response.data

            # Verify user was created with coordinates
            user = User.query.filter_by(email="coorduser@example.com").first()
            assert user is not None
            assert user.email_confirmed is False  # Should require confirmation
            assert user.latitude == 34.0522
            assert user.longitude == -118.2437

    def test_register_valid_data_skip_location(self, client, app):
        """Test registration with valid data skipping location."""
        with app.app_context():
            response = client.post(
                "/register",
                data={
                    "email": "skipuser@example.com",
                    "first_name": "Skip",
                    "last_name": "User",
                    "location_method": "skip",
                    "password": "skippassword123",
                    "age_confirm": True,
                    "confirm_password": "skippassword123",
                },
                follow_redirects=True,
            )

            assert response.status_code == 200
            assert b"Check your email" in response.data

            # Verify user was created without coordinates
            user = User.query.filter_by(email="skipuser@example.com").first()
            assert user is not None
            assert user.email_confirmed is False  # Should require confirmation
            assert user.latitude is None
            assert user.longitude is None
            assert user.digest_frequency == "weekly"

    def test_register_persists_selected_digest_frequency(self, client, app):
        """Test registration persists explicit digest frequency selection."""
        with app.app_context():
            response = client.post(
                "/register",
                data={
                    "email": "digestnone@example.com",
                    "first_name": "Digest",
                    "last_name": "None",
                    "location_method": "skip",
                    "digest_frequency": "none",
                    "password": "digestpassword123",
                    "age_confirm": True,
                    "confirm_password": "digestpassword123",
                },
                follow_redirects=True,
            )

            assert response.status_code == 200
            user = User.query.filter_by(email="digestnone@example.com").first()
            assert user is not None
            assert user.digest_frequency == "none"

    def test_register_redirects_to_resend_confirmation(self, client):
        """Test registration redirects to confirmation guidance page, not login."""
        response = client.post(
            "/register",
            data={
                "email": "redirectuser@example.com",
                "first_name": "Redirect",
                "last_name": "User",
                "location_method": "skip",
                "password": "redirectpassword123",
                "confirm_password": "redirectpassword123",
                "age_confirm": True,
            },
        )

        assert response.status_code == 302
        assert "/resend-confirmation" in response.location

    def test_register_confirmation_guidance_prefills_email_and_hides_resend(self, client):
        """Test post-registration guidance highlights next steps before resend."""
        response = client.post(
            "/register",
            data={
                "email": "guidanceuser@example.com",
                "first_name": "Guidance",
                "last_name": "User",
                "location_method": "skip",
                "age_confirm": True,
                "password": "guidancepassword123",
                "confirm_password": "guidancepassword123",
            },
            follow_redirects=True,
        )

        assert response.status_code == 200
        assert b"Check your email" in response.data
        assert b"guidanceuser@example.com" in response.data
        assert b"Didn't get the confirmation email? Click here to resend." in response.data
        assert b'class="collapse" id="resend-confirmation-panel"' in response.data
        assert b"Wrong email address?" in response.data

    def test_register_with_next_embeds_in_confirmation_url(self, app, client):
        """?next param on /register is embedded in the confirmation link so
        it survives cross-device / cross-browser email opens."""
        with patch("app.services.auth_service.send_confirmation_email") as mock_send:
            mock_send.return_value = True
            response = client.post(
                "/register?next=/share/giveaway/abc123",
                data={
                    "email": "nextuser@example.com",
                    "first_name": "Next",
                    "last_name": "User",
                    "location_method": "skip",
                    "age_confirm": True,
                    "password": "nextpassword123",
                    "confirm_password": "nextpassword123",
                },
                follow_redirects=False,
            )

        assert response.status_code == 302
        assert "/resend-confirmation" in response.location
        mock_send.assert_called_once()
        _, kwargs = mock_send.call_args
        assert kwargs.get("next_url") == "/share/giveaway/abc123"

    def test_confirm_email_redirects_to_login_with_next_from_url(self, client, app):
        """After email confirmation, the user is redirected to /login?next=<url>
        when ?next is embedded in the confirmation link URL."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)
            user.generate_confirmation_token()
            from app import db as _db

            _db.session.commit()
            token_value = user.email_confirmation_token

        response = client.post(
            f"/confirm/{token_value}?next=/share/giveaway/abc123", follow_redirects=False
        )

        assert response.status_code == 302
        assert "next=" in response.location
        assert "abc123" in response.location

    @pytest.mark.parametrize("next_value", OFF_SITE_NEXT_VALUES)
    def test_register_drops_off_site_next(self, app, client, next_value):
        """A next value that is not a path on this site never reaches the confirmation link."""
        with patch("app.services.auth_service.send_confirmation_email") as mock_send:
            mock_send.return_value = True
            response = client.post(
                "/register",
                query_string={"next": next_value},
                data={
                    "email": "offsitenext@example.com",
                    "first_name": "Next",
                    "last_name": "User",
                    "location_method": "skip",
                    "age_confirm": True,
                    "password": "nextpassword123",
                    "confirm_password": "nextpassword123",
                },
                follow_redirects=False,
            )

        assert response.status_code == 302
        mock_send.assert_called_once()
        _, kwargs = mock_send.call_args
        assert kwargs.get("next_url") is None

    @pytest.mark.parametrize("next_value", OFF_SITE_NEXT_VALUES)
    def test_confirm_email_drops_off_site_next(self, client, app, next_value):
        """Confirming with a next value that is not a path on this site goes to the plain login."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)
            user.generate_confirmation_token()
            db.session.commit()
            token_value = user.email_confirmation_token

        response = client.post(
            f"/confirm/{token_value}", query_string={"next": next_value}, follow_redirects=False
        )

        assert response.status_code == 302
        assert response.location == "/login"

    def test_confirm_email_without_next_redirects_to_plain_login(self, client, app):
        """After email confirmation with no next param, redirect is the plain
        /login without a next param."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)
            user.generate_confirmation_token()
            from app import db as _db

            _db.session.commit()
            token_value = user.email_confirmation_token

        response = client.post(f"/confirm/{token_value}", follow_redirects=False)

        assert response.status_code == 302
        assert "/login" in response.location
        assert "next=" not in response.location

    def test_opening_confirmation_link_asks_for_a_click_before_confirming(self, client, app):
        """Mail scanners open links without clicking anything, so a GET alone must not
        confirm the address. The page it shows keeps ?next for the button's POST."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)
            user.generate_confirmation_token()
            db.session.commit()
            user_id = user.id
            token_value = user.email_confirmation_token

        response = client.get(f"/confirm/{token_value}?next=/share/giveaway/abc123")

        assert response.status_code == 200
        assert f'action="/confirm/{token_value}'.encode() in response.data
        assert b'type="submit"' in response.data
        assert b"abc123" in response.data
        with app.app_context():
            assert db.session.get(User, user_id).email_confirmed is False

    def test_register_duplicate_email_confirmed(self, client, app, auth_user):
        """Test registration with duplicate confirmed email shows forgot-password link."""
        with app.app_context():
            user = auth_user()
            response = client.post(
                "/register",
                data={
                    "email": user.email,
                    "first_name": "Duplicate",
                    "last_name": "User",
                    "location_method": "skip",
                    "password": "duplicatepassword123",
                    "confirm_password": "duplicatepassword123",
                    "age_confirm": True,
                },
            )

            assert response.status_code == 200
            assert b"already registered" in response.data
            assert b"Forgot your password" in response.data or b"forgot-password" in response.data

    def test_register_duplicate_email_unconfirmed(self, client, app):
        """Test registration with duplicate unconfirmed email shows resend-confirmation link."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)
            db.session.commit()
            response = client.post(
                "/register",
                data={
                    "email": user.email,
                    "first_name": "Duplicate",
                    "last_name": "User",
                    "location_method": "skip",
                    "password": "duplicatepassword123",
                    "confirm_password": "duplicatepassword123",
                    "age_confirm": True,
                },
            )

            assert response.status_code == 200
            assert b"already registered" in response.data
            response_text = response.get_data(as_text=True).lower()
            assert "hasn&#39;t been confirmed" in response_text
            assert (
                "resend confirmation email" in response_text
                or "resend-confirmation" in response_text
            )

    def test_register_password_mismatch(self, client):
        """Test registration with password mismatch."""
        response = client.post(
            "/register",
            data={
                "email": "mismatch@example.com",
                "first_name": "Mismatch",
                "last_name": "User",
                "location_method": "skip",
                "password": "password123",
                "confirm_password": "differentpassword123",
                "age_confirm": True,
            },
        )

        assert response.status_code == 200
        assert b"Passwords must match" in response.data

    def test_register_email_error(self, app, client):
        """Test registration when email sending fails."""
        with app.app_context():
            with patch("app.services.auth_service.send_confirmation_email", return_value=False):
                response = client.post(
                    "/register",
                    data={
                        "email": "test@example.com",
                        "first_name": "Test",
                        "last_name": "User",
                        "password": TEST_PASSWORD,
                        "confirm_password": TEST_PASSWORD,
                        "location_method": "skip",
                        "age_confirm": True,
                    },
                    follow_redirects=True,
                )

                assert response.status_code == 200
                assert b"could not send the confirmation email yet" in response.data
                assert b"Your account is ready" in response.data
                assert b'class="collapse show" id="resend-confirmation-panel"' in response.data

    def test_register_submissions_are_rate_limited_per_client(self, app, client):
        """Sign-up submissions past the limit get the friendly 429 page, but the form
        itself still loads."""
        registration_data = {
            "email": "ratelimited@example.com",
            "first_name": "Rate",
            "last_name": "Limited",
            "location_method": "skip",
            "age_confirm": True,
            "password": "ratelimited123",
            "confirm_password": "ratelimited123",
        }
        original_limit = app.config["AUTH_REGISTER_RATE_LIMIT"]
        try:
            app.config["AUTH_REGISTER_RATE_LIMIT"] = "1 per minute"

            first_response = client.post("/register", data=registration_data)
            limited_response = client.post("/register", data=registration_data)
            page_response = client.get("/register")
        finally:
            app.config["AUTH_REGISTER_RATE_LIMIT"] = original_limit
            limiter.reset()

        assert first_response.status_code == 302
        assert limited_response.status_code == 429
        assert b"too many attempts from your connection" in limited_response.data
        assert page_response.status_code == 200

    def test_case_insensitive_login(self, client, app):
        """Test that login is case-insensitive for email addresses."""
        with app.app_context():
            # Create a user with lowercase email
            user = UserFactory(email="test@example.com", email_confirmed=True)
            circle = CircleFactory()
            circle.members.append(user)
            db.session.commit()

            # Test login with a small set of different cases (original + one variant)
            test_emails = [
                "test@example.com",  # Original
                "Test@example.com",  # Capitalized first letter
            ]

            for email in test_emails:
                response = client.post(
                    "/login",
                    data={"email": email, "password": TEST_PASSWORD},
                    follow_redirects=True,
                )

                assert response.status_code == 200, f"Failed for email: {email}"
                assert b"What's happening nearby" in response.data, f"Failed for email: {email}"

                # Logout after each test
                client.get("/logout")

    def test_case_insensitive_registration_duplicate_prevention(self, client, app):
        """Test that registration prevents duplicates regardless of case."""
        with app.app_context():
            # Register with lowercase email
            response = client.post(
                "/register",
                data={
                    "email": "unique@example.com",
                    "first_name": "First",
                    "last_name": "User",
                    "password": "password123",
                    "confirm_password": "password123",
                    "location_method": "skip",
                    "age_confirm": True,
                },
                follow_redirects=True,
            )
            assert response.status_code == 200

            # Try to register again with a small set of different cases - should fail
            test_emails = [
                "Unique@example.com",  # Capitalized first letter
                "UNIQUE@EXAMPLE.COM",  # All uppercase
            ]

            for email in test_emails:
                response = client.post(
                    "/register",
                    data={
                        "email": email,
                        "first_name": "Duplicate",
                        "last_name": "User",
                        "password": "password123",
                        "confirm_password": "password123",
                        "location_method": "skip",
                        "age_confirm": True,
                    },
                )

                assert response.status_code == 200, f"Failed for email: {email}"
                assert b"This email is already registered" in response.data, (
                    f"Failed for email: {email}"
                )

    def test_case_insensitive_resend_confirmation(self, client, app):
        """Test that resend confirmation is case-insensitive for email addresses."""
        with app.app_context():
            # Create an unconfirmed user with lowercase email
            UserFactory(email="confirm@example.com", email_confirmed=False)

            # Test resend confirmation with a small set of different cases
            test_emails = [
                "confirm@example.com",  # Original
                "Confirm@example.com",  # Capitalized first letter
            ]

            for email in test_emails:
                response = client.post(
                    "/resend-confirmation",
                    data={"email": email},
                    follow_redirects=True,
                )

                assert response.status_code == 200, f"Failed for email: {email}"
                assert b"We sent a new confirmation email" in response.data, (
                    f"Failed for email: {email}"
                )

    def test_registration_stores_lowercase_email(self, client, app):
        """Test that registration stores emails in lowercase format."""
        with app.app_context():
            # Register with mixed case email
            response = client.post(
                "/register",
                data={
                    "email": "TestUser@EXAMPLE.COM",
                    "first_name": "Test",
                    "last_name": "User",
                    "password": "password123",
                    "confirm_password": "password123",
                    "location_method": "skip",
                    "age_confirm": True,
                },
                follow_redirects=True,
            )

            assert response.status_code == 200

            # Check that the email is stored in lowercase
            user = User.query.filter_by(first_name="Test", last_name="User").first()
            assert user is not None
            assert user.email == "testuser@example.com"  # Should be stored as lowercase


class TestRegistrationBotTraps:
    """Sign-ups that look automated are turned away before an account is created."""

    @pytest.fixture(autouse=True)
    def min_fill_seconds(self, app):
        original = app.config["REGISTRATION_MIN_FILL_SECONDS"]
        app.config["REGISTRATION_MIN_FILL_SECONDS"] = 3
        yield
        app.config["REGISTRATION_MIN_FILL_SECONDS"] = original

    @staticmethod
    def _registration_data(**overrides):
        data = {
            "email": "traps@example.com",
            "first_name": "Trap",
            "last_name": "Tester",
            "location_method": "skip",
            "age_confirm": True,
            "password": "trappassword123",
            "confirm_password": "trappassword123",
        }
        data.update(overrides)
        return data

    @staticmethod
    def _account_count(app):
        with app.app_context():
            return User.query.filter_by(email="traps@example.com").count()

    def test_person_who_takes_their_time_gets_an_account(self, app, client):
        page = client.get("/register")
        started = re.search(rb'name="started" type="hidden" value="([^"]+)"', page.data).group(1)

        with patch("app.forms_auth.time") as mock_time:
            mock_time.time.return_value = time.time() + 10
            response = client.post(
                "/register", data=self._registration_data(started=started.decode())
            )

        assert response.status_code == 302
        assert self._account_count(app) == 1

    def test_submission_right_after_the_page_loads_is_turned_away(self, app, client):
        page = client.get("/register")
        started = re.search(rb'name="started" type="hidden" value="([^"]+)"', page.data).group(1)

        response = client.post("/register", data=self._registration_data(started=started.decode()))

        assert response.status_code == 200
        assert b"process that sign-up" in response.data
        assert self._account_count(app) == 0

    def test_filled_honeypot_is_turned_away(self, app, client):
        with app.app_context():
            started = issue_registration_started_token(now=time.time() - 10)

        response = client.post(
            "/register",
            data=self._registration_data(started=started, website="http://spam.example"),
        )

        assert response.status_code == 200
        assert b"process that sign-up" in response.data
        assert self._account_count(app) == 0

    @pytest.mark.parametrize(
        "first_name, last_name",
        [
            ("ZspMSWgBftjwEHvOnFjWgHCn", "XgpaMpyjmoggqgJDEW"),
            ("Trap", "qwrtpsdfghjklzxcvb"),
        ],
    )
    def test_generated_looking_name_is_turned_away(self, app, client, first_name, last_name):
        with app.app_context():
            started = issue_registration_started_token(now=time.time() - 10)

        response = client.post(
            "/register",
            data=self._registration_data(
                started=started, first_name=first_name, last_name=last_name
            ),
        )

        assert response.status_code == 200
        assert b"Enter your name as you normally write it." in response.data
        assert b"process that sign-up" not in response.data
        assert self._account_count(app) == 0

    def test_an_awkward_real_name_still_gets_an_account(self, app, client):
        with app.app_context():
            started = issue_registration_started_token(now=time.time() - 10)

        response = client.post(
            "/register",
            data=self._registration_data(
                started=started, first_name="Krzysztof", last_name="DeLaCruz-O'Brien"
            ),
        )

        assert response.status_code == 302
        assert self._account_count(app) == 1

    @pytest.mark.parametrize("started", ["", "not-a-signed-value"])
    def test_missing_or_forged_start_time_is_turned_away(self, app, client, started):
        response = client.post("/register", data=self._registration_data(started=started))

        assert response.status_code == 200
        assert b"process that sign-up" in response.data
        assert self._account_count(app) == 0


class TestProtectedRoutes:
    """Test that protected routes require authentication."""

    def test_list_item_requires_auth(self, client):
        """Test that listing items requires authentication."""
        response = client.get("/list-item")
        assert response.status_code == 302
        assert "/login" in response.location

    def test_profile_requires_auth(self, client):
        """Test that profile requires authentication."""
        response = client.get("/profile")
        assert response.status_code == 302
        assert "/login" in response.location

    def test_messages_requires_auth(self, client):
        """Test that messages require authentication."""
        response = client.get("/messages")
        assert response.status_code == 302
        assert "/login" in response.location

    def test_item_detail_requires_auth(self, client, app):
        """Test that item detail requires authentication."""
        with app.app_context():
            item = ItemFactory()
            response = client.get(f"/item/{item.id}")
            assert response.status_code == 302
            assert "/login" in response.location

    def test_tag_items_requires_auth(self, client, app):
        """Test that tag items page requires authentication."""
        with app.app_context():
            from tests.factories import TagFactory

            tag = TagFactory()
            response = client.get(f"/tag/{tag.id}")
            assert response.status_code == 302
            assert "/login" in response.location

    def test_category_items_requires_auth(self, client, app):
        """Test that category items page requires authentication."""
        with app.app_context():
            from tests.factories import CategoryFactory

            category = CategoryFactory()
            response = client.get(f"/category/{category.id}")
            assert response.status_code == 302
            assert "/login" in response.location


class TestEmailConfirmation:
    """Test email confirmation functionality."""

    def test_resend_confirmation_page(self, client):
        """Test resend confirmation page."""
        response = client.get("/resend-confirmation")
        assert response.status_code == 200
        assert b"Still need to confirm your email?" in response.data
        assert b'class="collapse show" id="resend-confirmation-panel"' in response.data
        assert b"Wrong email address?" in response.data

    def test_resend_confirmation_valid_email(self, client, app):
        """Test resending confirmation for valid unconfirmed email."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)

            response = client.post(
                "/resend-confirmation", data={"email": user.email}, follow_redirects=True
            )

            assert response.status_code == 200
            assert b"We sent a new confirmation email" in response.data
            assert user.email.encode() in response.data

    def test_resend_confirmation_already_confirmed(self, client, app):
        """Test resending confirmation for already confirmed email."""
        with app.app_context():
            user = UserFactory(email_confirmed=True)

            response = client.post("/resend-confirmation", data={"email": user.email})

            assert response.status_code == 302  # Redirects to login
            assert "/login" in response.location

    def test_resend_confirmation_nonexistent_email(self, client):
        """Test resending confirmation for nonexistent email."""
        response = client.post(
            "/resend-confirmation",
            data={"email": "nonexistent@example.com"},
            follow_redirects=True,
        )

        assert response.status_code == 200
        assert b"could not find an account with that email address" in response.data
        assert b'class="collapse show" id="resend-confirmation-panel"' in response.data

    def test_expired_confirmation_link_redirects_to_resend_guidance(self, client, app):
        """Test expired confirmation links land on resend-ready guidance."""
        with app.app_context():
            user = UserFactory(email_confirmed=False)
            token = user.generate_confirmation_token()
            user_email = user.email
            user.email_confirmation_sent_at = datetime.now(UTC) - timedelta(hours=25)
            from app import db as _db

            _db.session.commit()

        response = client.get(f"/confirm/{token}", follow_redirects=True)

        assert response.status_code == 200
        assert b"Get a new confirmation link" in response.data
        assert user_email.encode() in response.data
        assert b'class="collapse show" id="resend-confirmation-panel"' in response.data


GENERIC_PASSWORD_RESET_MESSAGE = (
    b"If an account with that email exists, password reset instructions have been sent."
)


class TestPasswordReset:
    """Test password reset functionality."""

    def test_forgot_password_page(self, client):
        """Test forgot password page."""
        response = client.get("/forgot-password")
        assert response.status_code == 200
        assert b"Forgot password" in response.data

    def test_forgot_password_valid_email(self, client, app, auth_user):
        """Test forgot password with valid email."""
        with app.app_context():
            user = auth_user()  # Call the function to get fresh user
            response = client.post(
                "/forgot-password", data={"email": user.email}, follow_redirects=True
            )

            assert response.status_code == 200
            assert GENERIC_PASSWORD_RESET_MESSAGE in response.data

    def test_forgot_password_invalid_email(self, client):
        """Test forgot password with invalid email."""
        response = client.post("/forgot-password", data={"email": "nonexistent@example.com"})

        assert response.status_code == 302
        assert response.location.endswith("/login")

    def test_forgot_password_answers_the_same_for_known_and_unknown_emails(
        self, client, app, auth_user
    ):
        """The form cannot be used to find out which addresses have accounts."""
        with app.app_context():
            user = auth_user()
            known_response = client.post(
                "/forgot-password", data={"email": user.email}, follow_redirects=True
            )

        unknown_response = client.post(
            "/forgot-password", data={"email": "nobody@example.com"}, follow_redirects=True
        )

        assert known_response.status_code == unknown_response.status_code
        assert GENERIC_PASSWORD_RESET_MESSAGE in known_response.data
        assert GENERIC_PASSWORD_RESET_MESSAGE in unknown_response.data

    def test_forgot_password_submissions_are_rate_limited_per_client(self, app, client):
        """Submissions past the limit get the friendly 429 page, but the form still loads."""
        original_limit = app.config["AUTH_RECOVERY_RATE_LIMIT"]
        try:
            app.config["AUTH_RECOVERY_RATE_LIMIT"] = "1 per minute"

            first_response = client.post("/forgot-password", data={"email": "who@example.com"})
            limited_response = client.post("/forgot-password", data={"email": "who@example.com"})
            page_response = client.get("/forgot-password")
        finally:
            app.config["AUTH_RECOVERY_RATE_LIMIT"] = original_limit
            limiter.reset()

        assert first_response.status_code == 302
        assert limited_response.status_code == 429
        assert b"too many attempts from your connection" in limited_response.data
        assert page_response.status_code == 200

    def test_resend_confirmation_submissions_are_rate_limited_per_client(self, app, client):
        """Resending a confirmation email is limited too: it also mails whatever address
        it is given."""
        original_limit = app.config["AUTH_RECOVERY_RATE_LIMIT"]
        try:
            app.config["AUTH_RECOVERY_RATE_LIMIT"] = "1 per minute"

            first_response = client.post("/resend-confirmation", data={"email": "who@example.com"})
            limited_response = client.post(
                "/resend-confirmation", data={"email": "who@example.com"}
            )
            page_response = client.get("/resend-confirmation")
        finally:
            app.config["AUTH_RECOVERY_RATE_LIMIT"] = original_limit
            limiter.reset()

        assert first_response.status_code == 302
        assert limited_response.status_code == 429
        assert b"too many attempts from your connection" in limited_response.data
        assert page_response.status_code == 200


class TestRedirectAfterLogin:
    """Test redirect functionality after login.

    These tests cover the full redirect-after-login flow:
    1. User tries to access a protected page
    2. Gets redirected to login with ?next= parameter
    3. Logs in successfully
    4. Gets redirected back to the original page
    """

    def test_login_without_next_redirects_to_circle_discovery_for_no_circle_user(
        self, client, app, auth_user
    ):
        """Test login without 'next' redirects zero-circle users to circle discovery."""
        with app.app_context():
            user = auth_user()
            response = client.post(
                "/login",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            assert b"Circles" in response.data
            assert b"Find circles" in response.data

    def test_login_without_next_redirects_home_when_user_has_circles(self, client, app, auth_user):
        """Test login without 'next' still redirects members to the homepage."""
        with app.app_context():
            user = auth_user()
            circle = CircleFactory()
            circle.members.append(user)
            db.session.commit()

            response = client.post(
                "/login",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            assert b"What's happening nearby" in response.data

    def test_login_with_valid_next_redirects_correctly(self, client, app, auth_user):
        """Test login with valid 'next' parameter redirects to intended page."""
        with app.app_context():
            user = auth_user()
            response = client.post(
                "/login?next=/profile",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            # Should be redirected to profile page
            assert b"My profile" in response.data or b"Profile" in response.data

    def test_login_with_external_url_ignores_next(self, client, app, auth_user):
        """Test that external URLs in 'next' parameter are ignored for security."""
        with app.app_context():
            user = auth_user()
            circle = CircleFactory()
            circle.members.append(user)
            db.session.commit()

            response = client.post(
                "/login?next=http://evil.com/phishing",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            # Should redirect to home page instead of external URL
            assert b"What's happening nearby" in response.data

    def test_login_with_protocol_relative_url_ignores_next(self, client, app, auth_user):
        """Test that protocol-relative URLs are ignored for security."""
        with app.app_context():
            user = auth_user()
            circle = CircleFactory()
            circle.members.append(user)
            db.session.commit()

            response = client.post(
                "/login?next=//evil.com/phishing",
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            # Should redirect to home page instead
            assert b"What's happening nearby" in response.data

    def test_full_redirect_flow_after_unauthorized_access(self, client, app, auth_user):
        """Test complete flow: unauthorized access -> login -> redirect back.

        This is the end-to-end test that validates the entire redirect feature:
        1. Accessing a protected route (without being logged in) sets 'next' parameter
        2. Login page is displayed with the 'next' parameter
        3. Form submission with 'next' parameter succeeds
        4. User is redirected to the originally requested page
        """
        with app.app_context():
            user = auth_user()

            # Step 1: Try to access protected route (circles page)
            response = client.get("/circles/", follow_redirects=False)
            assert response.status_code == 302
            assert "/login" in response.location
            assert "next=" in response.location  # Verify next parameter is set

            # Extract the redirect URL with next parameter
            login_url = response.location

            # Step 2: Go to login page (should have 'next' parameter)
            response = client.get(login_url)
            assert response.status_code == 200
            assert b"Log in" in response.data

            # Step 3: Login with the 'next' parameter in the URL
            response = client.post(
                login_url,
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=True,
            )

            assert response.status_code == 200
            # Should be redirected back to circles page
            assert b"Your circles" in response.data or b"Circles" in response.data

    def test_login_message_shown_on_unauthorized_access(self, client, app):
        """Test that a login message is shown when accessing protected routes."""
        with app.app_context():
            # Try to access a protected route
            response = client.get("/profile", follow_redirects=True)

            assert response.status_code == 200
            # Should show login message
            assert (
                b"Please log in to access this page" in response.data or b"Log in" in response.data
            )

    def test_login_form_preserves_next_parameter(self, client, app):
        """Test that the login form's action URL includes the 'next' parameter.

        This test validates the HTML template, not just the backend logic.
        Without the 'next' parameter in the form action, the parameter would be
        lost when the form is submitted via POST.
        """
        with app.app_context():
            # Access login page with 'next' parameter
            response = client.get("/login?next=/profile")

            assert response.status_code == 200
            # The form action should include the 'next' parameter
            # This ensures the parameter survives the form POST
            assert (
                b'action="/login?next=' in response.data
                or b'action="/login?next=%2Fprofile' in response.data
            )

    @pytest.mark.parametrize("next_value", OFF_SITE_NEXT_VALUES)
    def test_login_with_off_site_next_goes_to_default_page(
        self, client, app, auth_user, next_value
    ):
        """A next value that is not a path on this site is ignored."""
        with app.app_context():
            user = auth_user()
            circle = CircleFactory()
            circle.members.append(user)
            db.session.commit()

            response = client.post(
                "/login",
                query_string={"next": next_value},
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=False,
            )

            assert response.status_code == 302
            assert response.location == "/"

    @pytest.mark.parametrize(
        "next_value",
        ["/profile", "/find?q=drill&page=2", "/profile?tab=settings#digest"],
    )
    def test_login_with_local_next_redirects_to_that_path(self, client, app, auth_user, next_value):
        """A path on this site is followed as given, query string and fragment included."""
        with app.app_context():
            user = auth_user()
            response = client.post(
                "/login",
                query_string={"next": next_value},
                data={"email": user.email, "password": TEST_PASSWORD},
                follow_redirects=False,
            )

            assert response.status_code == 302
            assert response.location == next_value


class TestCSRFErrorHandler:
    """Test that CSRF errors are handled gracefully."""

    def test_csrf_error_redirects_to_login_with_message(self, app):
        """Test that a CSRF error shows a user-friendly message and redirects to login."""
        from app import create_app, db
        from conftest import TestConfig

        class CSRFEnabledConfig(TestConfig):
            WTF_CSRF_ENABLED = True
            WTF_CSRF_CHECK_DEFAULT = True

        csrf_app = create_app(CSRFEnabledConfig)
        with csrf_app.app_context():
            db.create_all()
            client = csrf_app.test_client()
            # POST without a valid CSRF token triggers CSRFError; follow redirect to login page
            response = client.post(
                "/login",
                data={
                    "email": "test@example.com",
                    "password": "password",
                },
                follow_redirects=True,
            )
            assert response.status_code == 200
            assert b"session has expired" in response.data or b"log in again" in response.data


class TestCSRFErrorForSignedInUsers:
    """A stale form must not send a user who is still signed in to the login page.

    Covers the two ways a signed-in user ends up holding a token the server rejects:
    the page sat open past WTF_CSRF_TIME_LIMIT, or the browser restarted and dropped
    the session cookie while the remember-me cookie kept them signed in.
    """

    ORIGIN = "https://localhost:5000"

    @pytest.fixture
    def csrf_app(self, app):
        from app import create_app
        from conftest import TestConfig

        class CSRFEnabledConfig(TestConfig):
            WTF_CSRF_ENABLED = True
            WTF_CSRF_CHECK_DEFAULT = True

        csrf_app = create_app(CSRFEnabledConfig)
        with csrf_app.app_context():
            yield csrf_app

    @staticmethod
    def _token(html):
        return re.search(rb'name="csrf_token" type="hidden" value="([^"]+)"', html).group(1)

    def _sign_in(self, client, user, remember=False):
        # The app runs as https here, so Flask-WTF also requires a same-site Referer.
        client.environ_base["HTTP_REFERER"] = f"{self.ORIGIN}/login"
        data = {
            "email": user.email,
            "password": TEST_PASSWORD,
            "csrf_token": self._token(client.get("/login").data).decode(),
        }
        if remember:
            data["remember_device"] = "y"
        response = client.post("/login", data=data)
        assert response.status_code == 302
        assert "/login" not in response.location

    def _post_profile(self, client, token, referrer="/profile"):
        client.environ_base["HTTP_REFERER"] = (
            referrer if referrer.startswith("http") else f"{self.ORIGIN}{referrer}"
        )
        return client.post("/profile", data={"csrf_token": token, "first_name": "Changed"})

    def test_token_older_than_limit_sends_user_back_to_the_page(self, csrf_app):
        user = UserFactory(email_confirmed=True)
        db.session.commit()
        client = csrf_app.test_client()
        # Sign in and load the page as if it all happened just past the limit ago.
        # Backdating the visit, rather than moving the clock forward for the submit,
        # keeps the session cookie's own signature in the past where Flask accepts it.
        # The sign-in is backdated too because the test's shared app context makes
        # Flask-WTF reuse the token it generated for the login form.
        opened_at = time.time() - csrf_app.config["WTF_CSRF_TIME_LIMIT"] - 60
        with patch("time.time", return_value=opened_at):
            self._sign_in(client, user)
            token = self._token(client.get("/profile").data).decode()

        response = self._post_profile(client, token, referrer="/profile?tab=settings")

        assert response.status_code == 302
        assert response.location == "/profile?tab=settings"
        page = client.get(response.location).data
        assert b"That page was out of date" in page
        assert b"log in again" not in page
        db.session.refresh(user)
        assert user.first_name != "Changed"

    def test_token_from_before_browser_restart_sends_remembered_user_back(self, csrf_app):
        user = UserFactory(email_confirmed=True)
        db.session.commit()
        client = csrf_app.test_client()
        self._sign_in(client, user, remember=True)
        token = self._token(client.get("/profile").data).decode()

        # Closing the browser drops the session cookie; the remember-me cookie stays.
        client.delete_cookie("session", domain="localhost")
        response = self._post_profile(client, token)

        assert response.status_code == 302
        assert response.location == "/profile"
        assert b"That page was out of date" in client.get("/profile").data

    def test_foreign_referrer_falls_back_to_home(self, csrf_app):
        user = UserFactory(email_confirmed=True)
        db.session.commit()
        client = csrf_app.test_client()
        self._sign_in(client, user)

        response = self._post_profile(client, "bogus", referrer="https://evil.example/profile")

        assert response.status_code == 302
        assert response.location == "/"

    def test_token_stays_valid_for_most_of_a_day(self, csrf_app):
        assert csrf_app.config["WTF_CSRF_TIME_LIMIT"] == 12 * 60 * 60

        user = UserFactory(email_confirmed=True)
        db.session.commit()
        client = csrf_app.test_client()
        eleven_hours_ago = time.time() - 11 * 60 * 60
        with patch("time.time", return_value=eleven_hours_ago):
            self._sign_in(client, user)
            token = self._token(client.get("/profile").data).decode()

        response = self._post_profile(client, token)

        assert response.status_code in (200, 302)
        if response.status_code == 302:
            assert response.location.startswith("/profile")
        assert b"That page was out of date" not in client.get("/profile").data


class TestLoginPageWhenSignedIn:
    """A user who is already signed in is sent on from /login rather than shown the form."""

    def test_signed_in_user_is_redirected_home(self, client, app, auth_user):
        with app.app_context():
            user = auth_user()
            circle = CircleFactory()
            circle.members.append(user)
            db.session.commit()
            login_user(client, user.email)

            response = client.get("/login")

            assert response.status_code == 302
            assert response.location == "/"

    def test_signed_in_user_follows_safe_next(self, client, app, auth_user):
        with app.app_context():
            user = auth_user()
            login_user(client, user.email)

            response = client.get("/login?next=/profile")

            assert response.status_code == 302
            assert response.location == "/profile"

    def test_signed_in_user_ignores_unsafe_next(self, client, app, auth_user):
        with app.app_context():
            user = auth_user()
            circle = CircleFactory()
            circle.members.append(user)
            db.session.commit()
            login_user(client, user.email)

            response = client.get("/login?next=https://evil.example/")

            assert response.status_code == 302
            assert response.location == "/"

    def test_submitting_login_for_another_account_names_the_signed_in_one(self, client, app):
        with app.app_context():
            signed_in = UserFactory(email_confirmed=True)
            other = UserFactory(email_confirmed=True)
            db.session.commit()
            login_user(client, signed_in.email)

            response = login_user(client, other.email)

            expected = f"You&#39;re already logged in as {signed_in.email}. To switch accounts, log out first."
            assert expected in response.get_data(as_text=True)

    def test_signed_out_user_sees_the_form(self, client):
        response = client.get("/login")

        assert response.status_code == 200
        assert b"Remember this device" in response.data


class TestAccountDeletion:
    """Test account deletion functionality."""

    def test_delete_account_page_requires_login(self, client):
        """Test that delete account page requires login."""
        response = client.get("/delete_account")
        assert response.status_code == 302  # Redirect to login

    def test_delete_account_notice_counts_overdue_approved_loans(self, client, app, auth_user):
        """Approved loans past their end date still appear in the outstanding loans notice."""
        with app.app_context():
            user = auth_user()
            past_start = date.today() - timedelta(days=20)
            past_end = date.today() - timedelta(days=5)
            LoanRequestFactory(
                item=ItemFactory(),
                borrower=user,
                start_date=past_start,
                end_date=past_end,
                status="approved",
            )
            LoanRequestFactory(
                item=ItemFactory(owner=user),
                borrower=UserFactory(),
                start_date=past_start,
                end_date=past_end,
                status="approved",
            )
            db.session.commit()

            summary = user.get_outstanding_loans_summary()
            assert summary["active_borrowing"] == 1
            assert summary["active_lending"] == 1
            assert summary["has_outstanding"] is True

            login_user(client, user.email)
            response = client.get("/delete_account")
            assert response.status_code == 200
            assert b"You have loans in progress." in response.data

    def test_delete_account_soft_delete_preserves_user_data(self, client, app, auth_user):
        """Test that account deletion uses soft delete to preserve user data for history."""
        with app.app_context():
            user = auth_user()
            user_id = user.id
            user_email = user.email

            login_user(client, user.email)

            response = client.post(
                "/delete_account", data={"confirmation": "DELETE MY ACCOUNT"}, follow_redirects=True
            )

            assert response.status_code == 200

            # Verify user was soft deleted (not hard deleted)
            soft_deleted_user = db.session.get(User, user_id)
            assert soft_deleted_user is not None
            assert soft_deleted_user.is_deleted is True
            assert soft_deleted_user.deleted_at is not None
            assert "deleted_" in soft_deleted_user.email  # Email should be anonymized
            assert soft_deleted_user.email != user_email  # Email changed
