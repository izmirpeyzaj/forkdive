"""Simple requests that need no model: "scroll down", "next tab", "open Paint".

Only a sentence that is nothing but such a command counts. Whatever is longer, unclear or could lose
something (closing, deleting, sending) returns None and goes to the model as before.
"""
import re, sys, unicodedata

import apps_index

CMD = "cmd" if sys.platform == "darwin" else "ctrl"
POLITE = r"(?:lutfen|please|hey|simdi|hadi|can you|could you)"
DOWN, UP = r"(?:asagi|asagiya|down)", r"(?:yukari|yukariya|up)"
GO = r"(?:kaydir|kaydirir misin|kaydirsana|in|inin|cik|git)"
SONG = r"(?:sarki|sarkiya gec|sarkiyi ac|parca|parcaya gec)"
KEYS = {
    r"(?:sonraki|diger) sekme(?:ye (?:gec|git))?|next tab": "ctrl+tab",
    r"onceki sekme(?:ye (?:gec|git|don))?|previous tab": "ctrl+shift+tab",
    r"yeni (?:bir )?sekme(?: ac)?|(?:open )?(?:a )?new tab": CMD + "+t",
    r"(?:sayfanin |en )(?:sonuna|altina|alta|asagiya?)(?: git| in| kaydir)?|(?:scroll |go )?to the (?:bottom|end)(?: of the page)?": "cmd+down" if CMD == "cmd" else "ctrl+end",
    r"(?:sayfanin |en )(?:basina|ustune|uste|yukariya?)(?: git| cik| kaydir)?|(?:scroll |go )?to the top(?: of the page)?": "cmd+up" if CMD == "cmd" else "ctrl+home",
    r"(?:bunu |onu )?kopyala|copy(?: (?:this|that|it))?": CMD + "+c",
    r"(?:bunu |onu |buraya )?yapistir|paste(?: (?:this|that|it|here))?": CMD + "+v",
    r"geri al|undo(?: (?:this|that|it))?": CMD + "+z",
    r"(?:hepsini|tumunu) sec|select all": CMD + "+a",
}
if sys.platform != "darwin":                         # its keyboard events have no media keys
    KEYS |= {
        r"sesi (?:biraz )?(?:ac|artir|yukselt)|(?:turn (?:the )?)?volume up|turn up the volume|louder": "volumeup",
        r"sesi (?:biraz )?(?:kis|azalt|dusur)|(?:turn (?:the )?)?volume down|turn down the volume|quieter": "volumedown",
        rf"(?:sonraki|diger) {SONG}|next (?:song|track)": "nexttrack",
        rf"onceki {SONG}|previous (?:song|track)": "prevtrack",
    }
REPEAT = {"volumeup": 4, "volumedown": 4}            # one press is 2 percent
AGAIN = re.compile(r"(?:biraz|bir|bi) (?:daha|tane daha)|tekrar(?:la)?|again|once more|a (?:little|bit) more|more")
OPEN = re.compile(rf"(?i)^(?:(.+?)\s+{apps_index.VERBS}|(?:open|launch|start)\s+(.+?))$")


def plain(text):
    """Lower case without accents and punctuation: "Aşağı kaydır." -> "asagi kaydir"."""
    text = unicodedata.normalize("NFD", text.replace("ı", "i")).lower()
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    words = " ".join(re.sub(r"[^\w ]", " ", text).split())
    return re.sub(rf"^(?:{POLITE} )+|(?: {POLITE})+$", "", words)


def scroll(words):
    """Notches of the wheel, negative is down; None when it is not a scroll."""
    for sign, way in ((-1, DOWN), (1, UP)):
        m = re.fullmatch(rf"(?:sayfayi |ekrani )?(biraz |az |cok |iyice )?(?:sayfayi )?{way} (?:dogru )?(biraz |az |cok |iyice )?(?:{GO})|"
                         rf"biraz (?:daha )?{way}|scroll (?:the page )?{way}(?: (?:a (?:little|bit)|a lot))?", words)
        if m:
            small, big = re.search(r"\b(biraz|az|little|bit)\b", words), re.search(r"\b(cok|iyice|lot)\b", words)
            return sign * (3 if small else 15 if big else 6)
    return None


def app(phrase):
    """The one installed application with exactly this name, also without its maker ("Chrome" for Google Chrome)."""
    names = apps_index._candidates(phrase)
    names += [n for n in (re.sub(r"[yn]?[ıiuü]$", "", names[0]),) if n and n not in names] if names else []     # makinesi-ni
    with apps_index._lock: apps = [a for a in apps_index.APPS if not re.match(r"(uninstall|kaldır)\b", a[0])]
    for name in names:
        for hits in ([a for a in apps if a[0] == name], [a for a in apps if re.fullmatch(rf"(google|microsoft|mozilla|adobe) {re.escape(name)}", a[0])]):
            if len({a[2] for a in hits}) == 1: return hits[0][1]
            if hits: return None                     # two programs with this name: the model can look
    return None


def match(text, last=None):
    """The command lines for this request as [(verb, argument)], or None: ask the model. last: the instant commands of the request before it."""
    if len(text) > 60: return None
    words = plain(text)
    if last and AGAIN.fullmatch(words): return last
    if n := scroll(words): return [("scroll", n)]
    for pattern, key in KEYS.items():
        if re.fullmatch(pattern, words): return [("key", key)] * REPEAT.get(key, 1)
    m = OPEN.match(re.sub(rf"(?i)^(?:(?:lütfen|please|hey)[ ,]+)+|(?:[ ,]+(?:lütfen|please))+$", "", text.strip(" .!?")))
    name = m and app(m[1] or m[2])
    return [("open", name)] if name else None
