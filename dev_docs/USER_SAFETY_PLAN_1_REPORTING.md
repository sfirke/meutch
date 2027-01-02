# User Safety, Part 1: Pruning, Reporting and the Reports Page

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Members can report a post, message, circle or person on the web and through the API, and admins can review those reports and remove posts.

**Architecture:** A `Report` row stores who reported what, plus a JSON copy of the content. `report_service` owns creating and resolving reports and is shared by the web and the API; `moderation_service` owns removing posts. Admin pages sit behind a new `moderator_required` check, which today means `is_admin`.

**Tech Stack:** Flask, SQLAlchemy, Alembic, Postgres, WTForms, marshmallow, pytest, Bootstrap 5.

**Spec:** `dev_docs/USER_SAFETY_DESIGN.md` (pull requests 1 to 3)

## Progress

| PR | Branch | Tasks | Status |
|---|---|---|---|
| 1 | `feat/prune-activity-log` | 1 | In review (#671) |
| 2 | `feat/report-content` | 2 to 5 | In review (#672) |
| 3 | `feat/reports-page` | 6 to 8 | In review (#673) |

PR 1 and PR 2 branch off `main`. PR 3 branches off PR 2, and also needs PR 1 merged into it for Task 6.

Later plans, each written when its turn comes, because they build on names that review may change here: suspension and the notice (PRs 4, 5), blocking (6, 7), word filter (8), terms (9), and the mobile app.

## Global Constraints

- Pull requests stay near 1,000 changed lines and never pass 1,500, tests included.
- Reported content stays up until an admin acts. Nobody is told who reported them.
- Mod checks use `can_moderate`, never `is_admin` directly.
- UI follows `STYLE_GUIDE.md`: sentence case, no em dashes, short and friendly.
- Required data is read with `row["key"]`, not `.get()`. Comments are few and short. Test behavior, not markup.
- Put the main checkout's `venv/bin` on `PATH`. Run only the test files named here, against a database of your own: create `meutch_test_safety` on the container at port 5433 and set `TEST_DATABASE_URL=postgresql://test_user:test_password@localhost:5433/meutch_test_safety` and `FLASK_ENV=testing`.
- Run `pre-commit run --files <touched files>` before each commit.
- Commits use Sam's git identity and mention no tooling. Pull request text explains itself without relying on `dev_docs/`.
- Each pull request updates the Progress table above for its own tasks, so the plan on `main` stays current.
- After opening each pull request, add a `CHANGELOG.md` entry ending in a link to it.
- Code comments, docs and pull request text leave out production details.

## Review Focus

1. **An admin is reported.** They must not learn of it from an email, the Reports page or the Activity page. Tests in Tasks 3, 6.
2. **The report form is submitted twice.** One report exists, and the second attempt gets a friendly message, not a 500. Test in Task 3.
3. **The author deletes the post before an admin looks.** The report still shows the copied text. Test in Task 6.
4. **Email is down.** The report is saved and the member sees success. Test in Task 3.
5. **The item was opened from a share link.** Someone outside the owner's circles can still report it. Test in Tasks 3 and 4.

## Files

| File | Responsibility |
|---|---|
| `app/cli.py` | `flask maintenance prune` |
| `app/models.py` | `Report`, `User.can_moderate` |
| `app/services/report_service.py` (new) | Finding a target, copying it, creating and resolving reports |
| `app/services/moderation_service.py` (new) | Removing posts |
| `app/forms_reports.py` (new) | Report, resolve and remove forms |
| `app/main/views/reports.py`, `app/templates/main/report.html` (new) | Report form page |
| `app/api/v1/reports.py`, `app/api/v1/schemas/reports.py` (new) | `POST /api/v1/reports` |
| `app/admin/reports.py`, `app/templates/admin/reports.html`, `report_detail.html` (new) | Reports page, kept out of the large `admin/routes.py` |
| `app/utils/email.py`, `app/utils/activity_events.py` | New emails and events |

---

# PR 1: Delete old activity log entries

### Task 1: Prune command

**Files:**
- Modify: `app/cli.py`, `app/__init__.py:126-131`, `DEPLOYMENT.md` (activity log section)
- Test: `tests/unit/test_cli_maintenance.py`

**Interfaces:**
- Produces: click group `maintenance`, command `prune` in `app/cli.py`, run as `flask maintenance prune`. Task 6 extends it.

- [x] **Step 1: Write the failing tests.** Use `ActivityLogFactory(occurred_at=...)` and the `runner` fixture, in the style of `tests/unit/test_cli_api_maintenance.py`.

```python
def test_prune_deletes_only_entries_past_the_retention_window(app, runner):
    # entries 91 and 89 days old, ACTIVITY_LOG_RETENTION_DAYS at its default of 90
    assert result.exit_code == 0
    assert remaining_ids == {entry_89_days_id}

def test_prune_refuses_a_retention_window_under_one_day(app, runner, monkeypatch):
    monkeypatch.setitem(app.config, "ACTIVITY_LOG_RETENTION_DAYS", 0)
    assert result.exit_code != 0
    assert ActivityLog.query.count() == 1
```

- [x] **Step 2:** Run `pytest tests/unit/test_cli_maintenance.py -v`. Expected: FAIL on import of `prune`.
- [x] **Step 3: Implement** `prune() -> None` with `@with_appcontext`. One `DELETE` where `occurred_at` is before naive UTC now minus the setting; echo the count. Raise `click.ClickException` when the setting is below 1, because 0 would empty the table. Register the group in `app/__init__.py`.
- [x] **Step 4:** Run the same command. Expected: 2 passed.
- [x] **Step 5:** In `DEPLOYMENT.md`, replace "Until it exists the Activity page shows a warning" with the command and a note to schedule it daily. Keep that the page warns when the oldest entry is more than ten days past the window.
- [x] **Step 6: Commit** `feat: add a command to delete old activity log entries`, then open the pull request.

Sam schedules the command in production after merging.

---

# PR 2: Report a post, message, circle or person

### Task 2: Report model

**Files:**
- Modify: `app/models.py`, `tests/factories.py`
- Create: `migrations/versions/20270102_reports.py` (`down_revision` is the head at the time; now `20261231_push_notifications`)
- Test: `tests/unit/test_report_model.py`

**Interfaces:**
- Produces `Report`, table `report`:

| Column | Type |
|---|---|
| `id` | UUID primary key |
| `reporter_id` | FK `users.id`, not null |
| `reported_user_id` | FK `users.id`, null only for circles |
| `target_type` | String(32): `TARGET_ITEM = "item"`, `TARGET_REQUEST = "request"`, `TARGET_MESSAGE = "message"`, `TARGET_CIRCLE = "circle"`, `TARGET_USER = "user"` |
| `target_id` | UUID, not null, no foreign key, so the report outlives the post |
| `reason` | String(32), a key of `Report.REASONS` |
| `details` | Text, nullable |
| `snapshot` | JSONB, not null |
| `status` | String(16): `STATUS_OPEN = "open"` (default), `STATUS_RESOLVED = "resolved"` |
| `outcome` | String(32), nullable: `OUTCOME_ACTION_TAKEN = "action_taken"`, `OUTCOME_NO_ACTION = "no_action"` |
| `resolution_note` | Text, nullable |
| `resolved_by_id` | FK `users.id`, nullable |
| `created_at`, `resolved_at` | DateTime; `created_at` defaults to `func.now()`, not null |

- Relationships `reporter`, `reported_user`, `resolved_by`. `Report.TARGET_TYPES` is a tuple of the five types.
- `Report.REASONS` maps, in this order: `harassment` "Harassment or hate", `sexual_content` "Sexual content", `prohibited_item` "Something that isn't allowed on Meutch", `scam` "Scam or misleading", `spam` "Spam", `other` "Something else".
- Unique partial index `uq_report_open_per_target` on `(reporter_id, target_type, target_id)` where `status = 'open'`, and an index on `(status, created_at)`.
- `ReportFactory`: an open report of an item, reason `spam`, with `reported_user` set to the item's owner.

- [x] **Step 1: Write the failing test**

```python
def test_a_member_can_report_again_once_the_first_report_is_resolved(db_session):
    first = ReportFactory(status=Report.STATUS_RESOLVED)
    ReportFactory(reporter=first.reporter, target_id=first.target_id)
    db_session.commit()
    with pytest.raises(IntegrityError):
        ReportFactory(reporter=first.reporter, target_id=first.target_id)
```

- [x] **Step 2:** Run `pytest tests/unit/test_report_model.py -v`. Expected: FAIL on import.
- [x] **Step 3:** Add the model, migration and factory.
- [x] **Step 4:** Run the test. Expected: 1 passed. Then run the migration up, down and up against a scratch database, and `flask db heads`. Expected: one head.
- [x] **Step 5: Commit** `feat: add a table for reports`.

### Task 3: Creating reports

**Files:**
- Create: `app/services/report_service.py`
- Modify: `app/utils/email.py`, `app/utils/activity_events.py`, `app/models.py` (`User.can_moderate`, `ActivityLog.TARGET_TYPE_REPORT = "report"`)
- Test: `tests/unit/services/test_report_service.py`

**Interfaces:**
- Consumes: `build_item_access_state`, `can_view_request`, `profile_access_reason`, `log_event`.
- Produces:
  - `User.can_moderate -> bool` property, returning `self.is_admin`
  - `report_service.get_reportable_target(reporter, target_type, target_id, *, share_token=None)` returns the model, or `None` when it doesn't exist (or is a deleted request or account). Raises `AuthorizationError` when the reporter can't see it, and `InvalidActionError` for their own content or the Meutch system account.
  - `report_service.create_report(reporter, target_type, target, reason, details=None) -> Report`
  - `email.send_report_notification_email(report) -> None`
  - Event `REPORT_CREATED = "report.created"`, label "Report sent", context keys `{"target_type", "reason"}`

Who can see what: items through `build_item_access_state` with the share token; requests through `can_view_request`; people through `profile_access_reason`; messages only for a participant in the conversation; any circle, since circle pages are open to every signed-in member.

Snapshot keys, all read from the real objects:

| Type | Keys |
|---|---|
| item | `name`, `description`, `tags`, `photos` (URLs), `is_giveaway` |
| request | `title`, `description` |
| circle | `name`, `description`, `photos` |
| user | `name`, `about_me`, `links` (URLs), `photos` |
| message | `messages`: up to 5 before, the reported one, up to 5 after, oldest first, each `sender_id`, `sender_name`, `sent_at` (ISO), `body`, `reported` (bool) |

- [x] **Step 1: Write the failing tests.** Patch `app.utils.email.send_email` to capture email.

```python
@pytest.mark.parametrize("target_type", Report.TARGET_TYPES)
def test_report_copies_the_content(...):        # snapshot holds the target's text; reported_user is its author, None for a circle

def test_message_snapshot_has_five_messages_either_side(...):
    # 13 messages, report the 7th
    assert [m["body"] for m in snapshot["messages"]] == [f"m{n}" for n in range(2, 13)]
    assert [m["body"] for m in snapshot["messages"] if m["reported"]] == ["m7"]

def test_cannot_report_an_item_you_cannot_see(...):             # AuthorizationError
def test_share_token_makes_an_item_reportable(...):             # token from app.utils.item_share
def test_cannot_report_a_message_in_someone_elses_conversation(...):  # AuthorizationError, even for an admin
def test_cannot_report_yourself_or_your_own_post(...):          # InvalidActionError
def test_second_open_report_is_a_conflict(...):                 # ConflictError, one row
def test_simultaneous_duplicate_is_a_conflict(...):             # force IntegrityError on commit; ConflictError, session still usable
def test_every_admin_is_emailed_except_the_reported_one(...):   # deleted admins are left out too
def test_report_is_saved_when_email_fails(...):                 # send_email raises; the row exists, nothing raised
def test_activity_entry_does_not_name_the_reported_person(...): # subject is None; target_type "report", target_id report.id
```

- [x] **Step 2:** Run `pytest tests/unit/services/test_report_service.py -v`. Expected: FAIL on import.
- [x] **Step 3: Implement.** Order: save and commit, then email inside a try that logs failures, then `log_event`. Conflict message: "You've already reported this. An admin will take a look." Email subject: `Meutch report: <reason label>`. Body: who reported, who or what was reported, reason, details and the copied text, escaped in the HTML version.
- [x] **Step 4:** Run that file and `tests/unit/test_activity_call_sites.py`. Expected: all pass.
- [x] **Step 5: Commit** `feat: save reports and email admins`.

### Task 4: Report form on the web

**Files:**
- Create: `app/forms_reports.py`, `app/main/views/reports.py`, `app/templates/main/report.html`
- Modify: `app/main/__init__.py` (import the view), `config.py`, `item_detail.html`, `requests/detail.html`, `user_profile.html`, `circle_details.html`, `view_conversation.html`, `main/terms.html`, `main/privacy_policy.html`
- Test: `tests/integration/test_report_routes.py`

**Interfaces:**
- Consumes: Task 3's two service functions.
- Produces: endpoint `main.report_content`, `GET|POST /report/<target_type>/<uuid:target_id>`, with optional `share_token` query parameter; `ReportForm(reason, details, submit)`, details up to 2,000 characters; config `REPORT_RATE_LIMIT`, default `"20 per hour"`, `"1000 per minute"` where the other test limits are set.

- [x] **Step 1: Write the failing tests**

```python
def test_login_required(client): ...                       # 302 to /login
def test_member_reports_an_item(...):                      # POST creates the report, redirects to main.index, flashes thanks
def test_reason_is_required(...):                          # 200, no report
def test_unknown_type_or_missing_target_is_404(...):
def test_target_you_cannot_see_is_403(...):
def test_share_token_survives_the_form(...):               # GET then POST with the token; report saved
def test_message_form_says_nearby_messages_are_shared(...):
def test_report_link_is_offered_on_others_posts_not_your_own(...):  # item, request, profile, message; looks for the report URL
```

- [x] **Step 2:** Run `pytest tests/integration/test_report_routes.py -v`. Expected: FAIL with 404s.
- [x] **Step 3: Implement.** Limit POSTs with `limiter.limit`, keyed by the signed-in member's id. Service errors flash and redirect home, except `AuthorizationError`, which is 403. Fixed copy:
  - Heading: "Report this post", "Report this message", "Report this circle" or "Report this person"
  - Intro: "Tell us what's wrong. Meutch's admins will see your name and a copy of what you're reporting. We won't tell the other person who reported them."
  - Extra line for messages: "We'll share this message with the admins, along with up to five messages before and after it."
  - Success: "Thanks for telling us. An admin will take a look."
- [x] **Step 4:** Add a quiet "Report" text link to the five pages. The item link passes on `share_token`. In conversations it goes on each message from the other person, never on automated ones.
- [x] **Step 5:** In the terms, section 6, add that abusive content and members are not tolerated and that every post, message, circle and profile has a Report link. In the privacy policy, add that reports keep a copy of the reported content, including nearby messages, that only admins see them, and that they are deleted one year after being resolved.
- [x] **Step 6:** Run the test file. Expected: all pass. Then check the five pages and the form at phone and desktop width with the `run-meutch` skill, and save screenshots for the pull request.
- [x] **Step 7: Commit** `feat: let members report posts, messages, circles and people`.

### Task 5: Report through the API

**Files:**
- Create: `app/api/v1/reports.py`, `app/api/v1/schemas/reports.py`
- Modify: `app/api/v1/__init__.py`
- Test: `tests/integration/test_api_reports.py`

**Interfaces:**
- Produces: `POST /api/v1/reports`, `@jwt_required()` and `@mutation_limit()`. Body: `target_type`, `target_id`, `reason` (required, validated against the model's values), `details` (optional, 2,000 characters), `share_token` (optional). Returns 201 with `{"report": {"id", "target_type", "target_id", "reason", "status", "created_at"}}`.

- [x] **Step 1: Write the failing tests**

```python
def test_requires_a_token(client): ...                     # 401
def test_member_reports_a_message(...):                    # 201, row saved, response keys exactly as above
def test_invalid_reason_is_a_validation_error(...):        # same status and shape as other schemas' errors
def test_missing_target_is_404(...):
def test_target_you_cannot_see_is_403(...):
def test_duplicate_is_409(...):
```

- [x] **Step 2:** Run `pytest tests/integration/test_api_reports.py -v`. Expected: FAIL with 404.
- [x] **Step 3:** Implement with `load_request_data` and the service functions, like `create_request` in `app/api/v1/requests.py`.
- [x] **Step 4:** Run the file. Expected: all pass.
- [x] **Step 5: Commit** `feat: add reporting to the API`, then open the pull request with the screenshots attached.

---

# PR 3: Reports page

### Task 6: Review and resolve reports

**Files:**
- Create: `app/admin/reports.py`, `app/templates/admin/reports.html`, `app/templates/admin/report_detail.html`
- Modify: `app/auth/decorators.py`, `app/admin/__init__.py`, `app/templates/admin/_tab_bar.html`, `app/services/report_service.py`, `app/forms_reports.py`, `app/utils/activity_events.py`, `app/utils/email.py`, `app/cli.py`, `config.py`
- Test: `tests/integration/test_admin_reports.py`, `tests/unit/test_cli_maintenance.py`

**Interfaces:**
- Produces:
  - `moderator_required` decorator, like `admin_required` but checking `can_moderate`
  - Endpoints `admin.reports` (`GET /admin/reports`), `admin.report_detail` (`GET /admin/reports/<uuid:report_id>`), `admin.resolve_report` (`POST /admin/reports/<uuid:report_id>/resolve`)
  - `report_service.reports_visible_to(moderator)`, a query leaving out reports about that moderator and keeping circle reports, whose `reported_user_id` is null
  - `report_service.resolve_report(report, moderator, outcome, note=None) -> Report`. Raises `AuthorizationError` for a report about the moderator and `ConflictError` if already resolved.
  - `ResolveReportForm(outcome, note, submit)`
  - Event `REPORT_RESOLVED = "report.resolved"`, label "Report resolved", context keys `{"outcome"}`, no subject
  - Config `REPORT_RETENTION_DAYS = 365`

- [x] **Step 1: Write the failing tests**

```python
def test_non_admins_are_refused(...):                      # 403 on all three
def test_open_reports_come_first_then_newest(...):
def test_circle_reports_are_listed(...):
def test_reported_admin_cannot_see_or_resolve_their_report(...):   # not in the list; detail and resolve are 404; still open
def test_reported_admin_learns_nothing_from_the_activity_page(...):
    # create through report_service; GET /admin/activity as that admin; "Report sent" row has no link to them
def test_detail_still_shows_the_copy_after_the_author_deletes_the_post(...):  # delete through item_service.delete_item
def test_resolving_records_outcome_note_who_and_when(...):
def test_resolving_twice_keeps_the_first_outcome(...):
def test_report_email_links_to_the_report(...):
def test_prune_deletes_reports_resolved_over_a_year_ago(...):
    # resolved 366 and 364 days ago, and an open one 400 days old: the last two remain
```

- [x] **Step 2:** Run `pytest tests/integration/test_admin_reports.py tests/unit/test_cli_maintenance.py -v`. Expected: new tests FAIL.
- [x] **Step 3: Implement.** List: 20 a page, showing when, type, reason, reported person, reporter and status. Detail: the copy, the details, a link to the original if it still exists, past reports about the same person, and the resolve form. Show copied text with `linkify`, which escapes it. Empty state: "No reports. All quiet." Add the Reports tab with the number of open reports that admin can see. Extend `prune` to delete reports whose `resolved_at` is past `REPORT_RETENTION_DAYS`.
- [x] **Step 4:** Run both files, `tests/unit/test_activity_call_sites.py` and `tests/integration/test_admin_activity.py`. Expected: all pass.
- [x] **Step 5: Commit** `feat: add a page for reviewing reports`.

### Task 7: Remove a reported post

**Files:**
- Create: `app/services/moderation_service.py`
- Modify: `app/admin/reports.py`, `app/templates/admin/report_detail.html`, `app/forms_reports.py`, `app/utils/email.py`
- Test: `tests/unit/services/test_moderation_service.py`, `tests/integration/test_admin_reports.py`

**Interfaces:**
- Consumes: `get_item_delete_blocker`, `delete_item_with_cleanup`, `resolve_report`.
- Produces:
  - `moderation_service.remove_reported_post(report, moderator, reason) -> None`, for items and requests. Raises `AuthorizationError` for a report about the moderator, `InvalidActionError` for other types or a missing post, `ConflictError` when a loan or handoff blocks it.
  - `email.send_post_removed_email(owner, post_title, reason) -> None`
  - `POST /admin/reports/<uuid:report_id>/remove-post` as `admin.remove_reported_post`; `RemovePostForm(reason, submit)`, reason required, up to 500 characters
  - `AdminAction.action_type` values `remove_item` and `remove_request`, details `target_name`, `post_title`, `reason`, `report_id`

- [x] **Step 1: Write the failing tests**

```python
def test_removing_an_item_deletes_it_and_records_it(...):       # item gone; AdminAction has the title and reason
def test_removing_a_request_hides_it(...):                      # status "deleted"
def test_removal_resolves_every_open_report_on_that_post(...):  # two reporters; both action_taken
def test_item_on_loan_is_not_removed(...):                      # ConflictError; item, report and AdminAction count unchanged
def test_author_email_gives_the_reason_and_not_the_reporter(...):
def test_post_is_still_removed_when_email_fails(...):
def test_remove_route_requires_a_reason(...):                   # integration; item still there
```

- [x] **Step 2:** Run both files. Expected: new tests FAIL.
- [x] **Step 3: Implement.** Check the blocker first. Put the `AdminAction` and resolved reports in the same transaction as the deletion, which commits inside `delete_item_with_cleanup`. Blocked message: "This item is part of a loan or giveaway handoff, so it can't be removed." The removal form warns: "This can't be undone. Conversations about the item are deleted too." Show the second sentence only for items.
- [x] **Step 4:** Run both files. Expected: all pass.
- [x] **Step 5: Commit** `feat: let admins remove a reported post`.

### Task 8: Site admins can edit any circle

**Files:**
- Modify: `app/services/circle_service.py:375`, `app/circles/routes.py:414`, `app/templates/circles/circle_details.html`, `app/utils/activity_events.py`
- Test: `tests/unit/services/test_circle_service.py`, `tests/integration/test_admin_reports.py`

**Interfaces:**
- Produces: `circle_service.can_edit_circle(circle, user) -> bool`, true for the circle's admins and for `can_moderate`, used by the service and the route. Event `CIRCLE_EDITED_BY_MODERATOR = "moderation.circle.edited"`, label "Circle edited by a site admin", target the circle, context keys `{"old_name"}`.

The edit form also holds circle type and location. Leaving those editable is simpler than a second form.

- [x] **Step 1: Write the failing tests**

```python
def test_site_admin_outside_the_circle_can_edit_it(...):    # name changes; one event with old_name
def test_circle_admins_own_edit_is_not_logged(...):         # also when that circle admin is a site admin
def test_ordinary_member_still_cannot_edit(...):            # AuthorizationError
def test_site_admin_sees_the_edit_link_on_a_circle_they_are_not_in(...):
```

- [x] **Step 2:** Run both files. Expected: new tests FAIL.
- [x] **Step 3:** Implement. Site admins gain no other circle powers.
- [x] **Step 4:** Run both files. Expected: all pass. Check the Reports page, a report and the removal form at phone and desktop width with the `run-meutch` skill.
- [x] **Step 5: Commit** `feat: let site admins edit any circle`, then open the pull request with screenshots.
- [x] **Step 6:** Update the status line in `USER_SAFETY_DESIGN.md`.
