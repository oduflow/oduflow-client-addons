"""Public copy and locale negotiation shared by Odoo and the offline renderer."""

import re


def messages(_=str):
    """Odoo supplies gettext for its installed languages. Old catalogs use English."""
    return dict(
        language=_("Language"),
        email=_("Email address"),
        consent=_("I agree to receive email."),
        send=_("Send confirmation email"),
        check=_("Check your email"),
        finish=_("Open the confirmation email to finish signing up."),
        confirm=_("Confirm your email"),
        signup=_("Confirm signup"),
        recipient=_("Confirmation address"),
        expires=_("This link expires in 24 hours."),
        confirmed=_("Email confirmed"),
        complete=_("Your signup is complete."),
        changed=_("Form changed"),
        current=_("Please fill in the current signup form."),
        unavailable=_("Link unavailable"),
        expired=_("Please fill in the signup form again."),
        invalid=_("Signup unavailable"),
        contact=_("Please contact the organizer or submit the current form."),
        missing=_("This form is unavailable."),
        parameters=_("Check the parameters in the form link."),
        fields=_("Check the required fields and their length."),
        address=_("Enter an example.test email address and agree to receive email."),
        reopen=_("Please reopen the form and try again."),
        retry=_("Too many requests. Please try again later."),
        busy=_("Service busy. Please try again."),
        problem=_("Check your details"),
        preferences=_("Email preferences"),
        receive=_("Receive email"),
        topics=_("Email topics"),
        save=_("Save preferences"),
        saved=_("Your email preferences have been saved."),
        conflict=_("Preferences changed. Review the current choices and save again."),
        no_preferences=_("Preference link unavailable."),
        invalid_topics=_("Check the selected topics."),
    )


ENGLISH = messages()
TAG = re.compile(r"[a-z]{2,3}(?:-[a-z0-9]{2,8}){0,3}")


def language_tag(value):
    tag = value.strip().lower().replace("_", "-") if isinstance(value, str) else ""
    return tag if TAG.fullmatch(tag) else ""


def match_language(locales, value):
    tag = language_tag(value)
    while tag:
        if tag in locales:
            return tag
        if "-" not in tag:
            return next((code for code in locales if code.startswith(tag + "-")), None)
        tag = tag.rpartition("-")[0]
    return None


def choose_language(locales, explicit=None, contact=None, browser=""):
    """Match URL then known contact then weighted browser choices, ignoring invalid tags."""
    for value in (explicit, contact):
        if match := match_language(locales, value):
            return match
    choices = []
    for item in browser.split(",")[:32]:
        tag, _, weight = item.partition(";")
        if weight:
            if not (
                quality := re.fullmatch(
                    r"\s*q=(0(?:\.\d{0,3})?|1(?:\.0{0,3})?)\s*", weight, re.I
                )
            ):
                continue
            if not (q := float(quality[1])):
                continue
        else:
            q = 1.0
        if match := match_language(locales, tag):
            choices.append((q, match))
    return max(choices, default=(0, "en"), key=lambda item: item[0])[1]


def copy_for(frame, language):
    return ENGLISH | frame.get("locales", {}).get(language, {}).get("messages", {})
