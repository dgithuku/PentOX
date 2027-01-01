"""Find and hide secrets in text that is about to leave the engagement.

This is pattern matching: it catches common forms, not everything. Always read a document before sending it.
"""

import re

MASK = "[hidden]"
_PASSWORD_TOOLS = r"(?:hydra|medusa|sshpass|netexec|nxc|crackmapexec|evil-winrm|smbmap|mysql)"
# Each pattern hides only its group "x".
RULES = [
    (name, re.compile(pattern, flags))
    for name, pattern, flags in [
        ("private key", r"(?P<x>-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z))", re.S),
        ("password hash", r"(?P<x>\$(?:1|2[abxy]|5|6|y|apr1|argon2id?)\$[^\s:]+)", 0),
        ("Windows password hash", r"\b(?P<x>[0-9a-f]{32}:[0-9a-f]{32})\b", re.I),
        (
            "access key",
            r"\b(?P<x>(?:AKIA|ASIA)[0-9A-Z]{16}|gh[pousr]_[A-Za-z0-9]{30,}|eyJ[\w-]+\.eyJ[\w-]+\.[\w-]*)",
            0,
        ),
        ("login header", r"authorization:[ \t]*(?:bearer|basic|digest|ntlm)[ \t]+(?P<x>[^\r\n'\"]+)", re.I),
        ("session cookie", r"(?:set-)?cookie:[ \t]*[^=\s]+=(?P<x>[^;\s'\"]+)", re.I),
        ("password in an address", r"//[^\s/:@]+:(?P<x>[^\s/]+)@(?=[\w\[])", 0),
        (
            "password in a login",
            r"(?<![\w/:])(?!(?:mailto|e-?mail):)(?:[\w.-]+/)?[\w.$-]+:(?P<x>[^\s:/]+)@(?=[\w-]+\.)",
            re.I,
        ),
        ("password option", r"(?:^|\s)--?(?:password|passwd|pass)(?:[ =])(?P<x>'[^']*'|\"[^\"]*\"|\S+)", re.I),
        ("password option", r"\b" + _PASSWORD_TOOLS + r"\b[^\n]*?\s-p[ ]?(?P<x>'[^']*'|\"[^\"]*\"|\S+)", 0),
        ("password option", r"\bldap\w+\b[^\n]*?\s-w[ ]?(?P<x>'[^']*'|\"[^\"]*\"|\S+)", 0),
        ("password option", r"\s-U[ ]?['\"]?[^\s%'\"]+%(?P<x>[^\s'\"]+)", 0),
        (
            "password",
            r"(?<![a-z])(?:pass(?:word|wd|phrase|code)?|pwd|secret|token|api[_ -]?key)[\"']?[ \t]*[:=][ \t]*"
            r"[\"']?(?P<x>[^\s\"'&;,]+)",
            re.I,
        ),
    ]
]


def hide(text):
    """Return the text with secrets masked, and the kinds of secret that were found."""
    kinds = []
    for name, rule in RULES:

        def swap(m, name=name):
            if m.group("x").strip("'\"") == MASK:
                return m.group(0)
            kinds.append(name)
            a, b = m.span("x")
            return m.group(0)[: a - m.start()] + MASK + m.group(0)[b - m.start() :]

        text = rule.sub(swap, text)
    return text, kinds
