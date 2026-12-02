"""flag_enabled stand-ins for patching the deployment flags in tests."""


def brc(flag_name, **kwargs):
    return flag_name == "BRC_ONLY"


def lrc(flag_name, **kwargs):
    return flag_name == "LRC_ONLY"


def neither(flag_name, **kwargs):
    return False
