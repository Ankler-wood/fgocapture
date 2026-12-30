"""Only public captions live here. Raw detection keys stay unchanged."""
ANDROID = "简中服·安卓B"
IOS = "简中服·iOS"
CHANNEL = "简中服·渠道服"
TRADITIONAL = "繁中服"
JAPAN = "日服"
OTHER = "其他独立区服"
PUBLIC = (ANDROID, IOS, CHANNEL, TRADITIONAL, JAPAN, OTHER)
REGIONS = {"简中服-安卓区":ANDROID, "简中服-iOS区":IOS, "简中服-渠道服":CHANNEL,
           "日服":JAPAN, "美服":OTHER, "韩服":OTHER, "繁中服":TRADITIONAL}

def caption(region, fallback=""):
    return REGIONS.get(region) or (fallback if fallback in PUBLIC else "")
