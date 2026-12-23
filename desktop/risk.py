"""Which actions need the user's yes first: sending, buying, deleting.

The decision is made here, from the name of the control that is about to be pressed, not by the model.
It can only know what the system tells it: a control without a readable name passes.
"""
import re, unicodedata

import hands
from i18n import t

BUTTON, EDIT, LINK, MENU_ITEM, DOCUMENT, SPLIT = 50000, 50004, 50005, 50011, 50030, 50031
PRESSED = {BUTTON, LINK, MENU_ITEM, SPLIT}
CHATS = r"whatsapp|telegram|discord|slack|ms-teams|teams|signal|messenger|skype|viber|wechat"
CHAT_PAGE = re.compile(r"\b(whatsapp|telegram|discord|slack|microsoft teams|messenger|google chat|instagram)\b")
MAIL_PAGE = re.compile(r"\b(gmail|outlook|proton mail|yahoo mail|yandex mail)\b")
BROWSERS = {"chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "arc", "zen"}
MAILS = {"outlook", "olk", "thunderbird", "hxoutlook"}

# English puts the verb first, Turkish puts it last. Without accents, see plain().
ENGLISH = re.compile(r"(send|post|publish|submit|tweet|delete|remove|erase|discard|uninstall|empty (the )?(recycle bin|trash|bin)|"
                     r"buy|pay|purchase|subscribe|donate|order now|place (your |my )?(order|bid)|complete (your |my )?(order|purchase|payment)|"
                     r"confirm (your |my |and |the )?(order|purchase|pay|payment|transfer|deletion)|transfer (money|funds)|"
                     r"factory reset|reset this pc|surrender|(don'?t|do not) save)\b")
TURKISH = re.compile(r"(?:^|.* )(gonder|yayinla|paylas|tweetle|sil|kaldir|bosalt|satin al|satin alin|ode|odeme yap|odemeyi (yap|onayla|tamamla)|"
                     r"siparis ver|siparisi (ver|onayla|tamamla)|(alisverisi|satin almayi) (onayla|tamamla)|abone ol|bagis yap|transfer et|"
                     r"havale yap|teslim ol|kaydetme|sifirla)(in|yin|un|iniz)?")
YES = set("evet tamam olur onay onayla onayliyorum gonder sil al ode yap devam tabii tabi peki et lutfen "
          "yes yeah yep ok okay sure allow confirm send delete buy pay do it go ahead please".split())
SURE = set("evet tamam olur onay onayla onayliyorum gonder sil yap yes yeah yep ok okay sure allow confirm send delete ahead".split())
NO = set("hayir yok olmaz istemiyorum gonderme silme alma odeme yapma dur durdur iptal vazgec vazgectim birak no nope not don't dont stop cancel never".split())


def plain(text):
    """Lower case without accents, shortcuts and punctuation: "GÖNDER (Ctrl+Enter)" -> "gonder"."""
    text = re.sub(r"\([^)]*\)|\t.*", " ", text.replace("ı", "i").replace("’", "'"))
    text = unicodedata.normalize("NFD", text).lower()
    text = "".join(c for c in text if unicodedata.category(c) not in ("Mn", "Cf"))
    return " ".join(re.sub(r"[^\w' ]", " ", text).split())


def risky_name(name):
    words = plain(name)
    return bool(words) and len(words) <= 60 and bool(ENGLISH.match(words) or TURKISH.fullmatch(words))


WANTED = re.compile(r"\b(send|post|publish|submit|delete|remove|erase|uninstall|buy|pay|purchase|order|"
                    r"gonder|yayinla|paylas|sil(?!gi)|kaldir|satin al|ode(?!v)|siparis)")


def wanted(requests):
    """Did the user ask for something of this kind? Then its result has to be seen before it is reported."""
    return any(WANTED.search(plain(r)) for r in requests)


def answer(text):
    """True for a clear yes, False for a no, None for anything else: that is a new instruction, never a permission."""
    words = plain(text).split()
    if any(w in NO for w in words): return False
    return True if words and len(words) <= 5 and all(w in YES for w in words) and any(w in SURE for w in words) else None


def place(h):
    """(is a chat, is a mail program) for the window that gets the keys."""
    app, page = hands.proc_name(h), plain(hands.title(h))
    if app in BROWSERS: return bool(CHAT_PAGE.search(page)), bool(MAIL_PAGE.search(page))
    return bool(re.match(rf"({CHATS})\b", app)), app in MAILS


def check(verb, arg, shot):
    """None, or (what exactly is asked for, the question for the user). Runs right before the action."""
    if not hands.label: return None
    h = hands.front()
    where = hands.title(h)[:60] if h else ""
    if verb in ("click", "double"):
        kind, name = hands.label(*shot.to_screen(*arg))
        return pressing(h, where, name) if kind in PRESSED and risky_name(name) else None
    if verb not in ("key", "hold"): return None
    keys = set(hands.vks(arg))
    enter, delete = 0x0D in keys, 0x2E in keys
    if not (enter or delete or 0x20 in keys): return None
    kind, name = hands.focused()
    if kind in PRESSED: return pressing(h, where, name) if not delete and risky_name(name) else None
    if delete:                                       # inside text it only removes a letter
        return None if kind in (EDIT, DOCUMENT) else (("delete", h), t("risk.delete", where=where))
    if enter and h:
        chat, mail = place(h)
        search = re.search(r"\b(search|find|ara|arat|arama)\b", plain(name))
        if (chat and 0x10 not in keys or mail and 0x11 in keys) and not search: return ("send", h), t("risk.send", where=where)
    return None


def pressing(h, where, name):
    return ("press", plain(name), h), t("risk.press", name=" ".join(name.split())[:60], where=where)
