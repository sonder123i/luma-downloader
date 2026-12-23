"""An explicit resolution ceiling never means an exact single-video choice."""
LIMITS = (2160, 1440, 1080, 720, 480, 360)


def valid_limit(value):
    return type(value) is int and value in LIMITS


def constraint_for(height, limit):
    if limit is not None:
        if not valid_limit(limit) or height is not None:
            raise ValueError("invalid batch resolution")
        return f"[height<={limit}]"
    return f"[height={int(height)}]" if height else ""


def limit_options(limit):
    return {"height_limit": limit} if limit is not None else {}
