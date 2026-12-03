from urllib.parse import urlsplit


def is_safe_url(target):
    """
    Check if a redirect target is a path on this site (prevents open redirects).
    Only local paths are accepted: every ``next`` the app generates is one, and
    browsers read backslashes, extra slashes and stripped whitespace as another host.
    """
    if not isinstance(target, str) or not target.startswith("/") or target.startswith("//"):
        return False
    # isprintable() rejects control characters and every whitespace except a plain space.
    if "\\" in target or " " in target or not target.isprintable():
        return False
    parsed = urlsplit(target)
    return not parsed.scheme and not parsed.netloc


def local_referrer_path(request):
    """
    The path (and query) of the request's Referer when it is a page on this site,
    otherwise None. The Referer comes from the browser, so it is checked against the
    request's own host and then held to the same rules as any other redirect target.
    """
    referrer = request.referrer
    if not referrer:
        return None
    parsed = urlsplit(referrer)
    if parsed.netloc != request.host:
        return None
    target = parsed.path or "/"
    if parsed.query:
        target = f"{target}?{parsed.query}"
    return target if is_safe_url(target) else None
