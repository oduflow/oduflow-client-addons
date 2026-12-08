"""Subject and HTML personalization shared by Odoo preview and SMTP delivery."""

import html
import re
from html.parser import HTMLParser


EMAIL_TOKEN = re.compile(r"\{\{(?:name|(event|journey)\.([a-zA-Z0-9_-]+))\}\}")


class PersonalizedBody(HTMLParser):
    """Expand scoped values in text nodes while retaining the template markup."""

    def __init__(self, source, resolve, name):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.resolve = resolve
        self.name = html.escape(name)
        self.lines = [0] + [m.end() for m in re.finditer("\n", source)]
        self.parts = []
        self.end = 0

    def handle_data(self, data):
        if self.cdata_elem or not ("{{event." in data or "{{journey." in data):
            return
        line, column = self.getpos()
        start = self.lines[line - 1] + column
        self.parts.append(self.source[self.end : start].replace("{{name}}", self.name))
        self.parts.append(
            EMAIL_TOKEN.sub(
                lambda match: html.escape(self.resolve(match)),
                data,
            )
        )
        self.end = start + len(data)

    def render(self):
        self.feed(self.source)
        self.close()
        self.parts.append(self.source[self.end :].replace("{{name}}", self.name))
        return "".join(self.parts)


def render_email(subject, body, name, values):
    """Render a template once and return the subject and HTML before transport links."""
    def resolve(match):
        namespace, key = match.groups()
        if namespace is None:
            return name
        if namespace == "event" and "event_values" not in values:
            # Historical templates keep event tokens literal outside event enrollments.
            return match[0]
        return values.get(f"{namespace}_values", {}).get(key, "")

    rendered_subject = EMAIL_TOKEN.sub(
        lambda match: " ".join(resolve(match).splitlines()), subject
    )
    if "{{journey." in body or ("event_values" in values and "{{event." in body):
        content = PersonalizedBody(body, resolve, name).render()
    else:
        content = body.replace("{{name}}", html.escape(name))
    return rendered_subject, content
