"""Compatibility re-export layer for domain-specific form modules.

This module exists to maintain backwards compatibility for imports that have not
yet been updated. Do NOT add new forms here — add them in the appropriate
domain module (forms_items.py, forms_loans.py, etc.) and import from there directly.
"""

from app.forms_auth import (
    ForgotPasswordForm,
    LoginForm,
    RegistrationForm,
    ResendConfirmationForm,
    ResetPasswordForm,
)
from app.forms_circles import (
    CircleCreateForm,
    CircleJoinRejectionForm,
    CircleJoinRequestForm,
    CircleSearchForm,
    CircleUuidSearchForm,
)
from app.forms_contact import ContactForm
from app.forms_items import (
    ChangeRecipientForm,
    ConfirmHandoffForm,
    DeleteItemForm,
    ListItemForm,
    ReleaseToAllForm,
    SelectRecipientForm,
)
from app.forms_loans import ExtendLoanForm, LoanRequestForm, RequestExtensionForm
from app.forms_messaging import BulkActionForm, MessageForm
from app.forms_profile import (
    DeleteAccountForm,
    DigestSettingsForm,
    EditProfileForm,
    UpdateLocationForm,
    VacationModeForm,
)
from app.forms_requests import ItemRequestForm
from app.forms_shared import (
    DIGEST_FREQUENCY_CHOICES,
    EmptyForm,
    OptionalFileAllowed,
    OptionalURL,
)

__all__ = [
    "BulkActionForm",
    "ChangeRecipientForm",
    "CircleCreateForm",
    "CircleJoinRejectionForm",
    "CircleJoinRequestForm",
    "CircleSearchForm",
    "CircleUuidSearchForm",
    "ConfirmHandoffForm",
    "ContactForm",
    "DIGEST_FREQUENCY_CHOICES",
    "DeleteAccountForm",
    "DeleteItemForm",
    "DigestSettingsForm",
    "EditProfileForm",
    "EmptyForm",
    "ExtendLoanForm",
    "ForgotPasswordForm",
    "ItemRequestForm",
    "ListItemForm",
    "LoanRequestForm",
    "LoginForm",
    "MessageForm",
    "OptionalFileAllowed",
    "OptionalURL",
    "RegistrationForm",
    "ReleaseToAllForm",
    "RequestExtensionForm",
    "ResendConfirmationForm",
    "ResetPasswordForm",
    "SelectRecipientForm",
    "UpdateLocationForm",
    "VacationModeForm",
]
