from allauth.account.urls import urlpatterns as all_patterns
from django.conf import settings
from django.urls import path
from django.views.generic import RedirectView
from flags.urls import flagged_paths

"""Include a subset of patterns from allauth.account."""


urlpatterns = []


names_to_include = {
    "account_email_verification_sent",
    "account_confirm_email",
    "account_inactive",
}
for pattern in all_patterns:
    if pattern.name in names_to_include:
        urlpatterns.append(pattern)


# Many allauth views (e.g., confirm email, inactive account, social login
# cancelled) reverse "account_login" to build context the templates do not use.
# Route it to the project's login page instead of allauth's.
for pattern in all_patterns:
    if pattern.name == "account_login":
        urlpatterns.append(
            path(
                str(pattern.pattern),
                RedirectView.as_view(url=settings.LOGIN_URL, query_string=True),
                name=pattern.name,
            )
        )


# Only include the view for managing emails if users are allowed to have
# multiple emails.
names_to_include_if_multiple_emails_allowed = {
    "account_email",
}
with flagged_paths("MULTIPLE_EMAIL_ADDRESSES_ALLOWED") as f_path:
    for pattern in all_patterns:
        if pattern.name in names_to_include_if_multiple_emails_allowed:
            urlpatterns.append(
                f_path(
                    str(pattern.pattern),
                    pattern.callback,
                    pattern.default_args,
                    pattern.name,
                )
            )
