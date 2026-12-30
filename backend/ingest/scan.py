"""Virus-scan hook for uploads (spec NFR: "uploads ... have a virus-scan hook").

validate_template_pptx calls scan_upload(data) after the size check and before the
file is parsed or written anywhere. The default accepts everything: v1 ships no
real scanner. A deployment plugs one in by replacing this function (for example
`backend.ingest.scan.scan_upload = my_scanner`); it must raise ValueError to reject.
Its message is never shown to the user.
"""


def scan_upload(data: bytes) -> None:
    """Default hook: no scanner configured, so nothing is rejected."""
    return None
