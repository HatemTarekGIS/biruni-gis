"""Why a way did not work (lane C): the reasons and their one sentence (plan section 6.3).

choose.after_failure knows: the BLOCKING reasons of choose.py (nothing else is offered), "p2pfail" for live_view;
every other reason gives the next way of the purpose. The reasons in PENDING are not failures of the way: something is
open or on its way, so the caller shows the sentence and offers no other way (do not call after_failure for them)."""
import re

from ...i18n import tr

PENDING = ("opened", "waiting", "join_later", "preparing", "drawing", "need_room", "in_room", "paused",
           "drive_folder")      # drive_folder: the room is open, only its folder in Google Drive is missing

# (the owner's whole English sentence, reason). A "{...}" in a sentence stands for any text.
# Old and reworded sentences are both here (reword.TABLE).
SIGNALS = (
    ("No relay can be reached. Check this computer's internet connection.", "no_relay"),
    ("This computer is not connected to the internet now. Phones keep what they take and send it later.", "no_relay"),
    ("This computer is not connected to the internet now. Viewers cannot reach the map until it is.", "offline"),
    ("The phone page could not be trusted: no link was shown.", "door"),
    ("No network found. Connect this computer to the Wi-Fi or the phone's hotspot.", "no_network"),
    ("Port {p} is busy ({e}).", "port"),
    ("The tunnel token is not right. Copy the command Cloudflare shows again and paste it.", "own_setup"),
    ("Write the tunnel's address, for example photos.mydomain.com.", "own_setup"),
    ("Sharing could not start: {e}", "connect"),
    ("The bridge stopped ({e}). Press Stop, then «Start receiving photos».", "connect"),
    ("The connection stopped ({e}). Press Stop, then «Start receiving photos».", "connect"),
    ("A viewer's network did not allow a direct link. They can try another network or Wi-Fi.", "p2pfail"),
    ("A viewer's network did not allow a direct link. Send a map link instead; it opens on every network.", "p2pfail"),
    ("The map is larger than {n} MB. Choose fewer layers or columns.", "too_large"),
    ("The dashboard is too large for one file. Remove a widget or filter the data, then publish again. "
     "Nothing was published.", "too_large"),
    ("This map was published {n} times today. Publish it again tomorrow.", "daily_limit"),
    ("This dashboard was published {n} times today. Publish it again tomorrow.", "daily_limit"),
    ("This map was published a moment ago. Wait a minute, then publish again.", "too_soon"),
    ("This dashboard was published a moment ago. Wait a minute, then publish again.", "too_soon"),
    ("Save the project first: Biruni keeps the map's link with it, to update or remove the map later.", "unsaved"),
    ("Save the project first: Biruni keeps the dashboard's link with it, to update or remove it later.", "unsaved"),
    ("The file is open in another program. Close it and try again.", "file_open"),
)
_CODES = {"offline": "offline", "signin": "signin", "denied": "denied", "scope": "scope", "full": "full",
          "forbidden": "forbidden", "gone": "gone", "busy": "busy", "cancelled": "cancelled", "other": "refused",
          "p2pfail": "p2pfail"}


def _sentences():
    return {
        "cancelled": tr("It was not finished. Nothing was sent."),
        "unsaved": tr("Save the project first: what you share belongs to it."),
        "no_layers": tr("Add a layer first, then share it."),
        "error": tr("This did not work. Check what was sent in the panel that opened, then try again."),
        "unknown": tr("Biruni cannot tell whether this worked. Check the panel before you rely on it."),
        "offline": tr("This computer could not reach the internet. Check the connection, then try again."),
        "no_relay": tr("This computer is not connected to the internet now. Phones keep what they take and send it "
                       "later."),
        "signin": tr("The sign-in to Google has ended. Sign in again, then try again."),
        "denied": tr("Google was not given permission, so nothing was published. Try again and allow it."),
        "scope": tr("One box on Google's page was not ticked, so nothing was published. Try again and tick it."),
        "full": tr("Your Google Drive is full. Free some space, then try again."),
        "forbidden": tr("This Google account does not allow sharing with a link. Use another account, or save a file "
                        "instead."),
        "gone": tr("The published item was not found in this Google account. Publish it again."),
        "busy": tr("Google is busy now. Try again in a few minutes."),
        "refused": tr("Google did not accept the upload. Try again later, or save a file instead."),
        "too_large": tr("The map is too large for a link. Choose fewer layers, or make a file."),
        "daily_limit": tr("It was published too many times today. Publish it again tomorrow, or make a file."),
        "too_soon": tr("It was published a moment ago. Wait a minute, then publish again."),
        "p2pfail": tr("A viewer's network did not allow a direct connection. Send a map link instead; it opens on "
                      "every network."),
        "door": tr("The phone page could not be trusted, so no code is shown. Try again later, or use a phone on the "
                   "same Wi-Fi."),
        "port": tr("Another program is in the way of receiving. Close it, then try again."),
        "no_network": tr("This computer has no network. Join a Wi-Fi or a phone's hotspot, then try again."),
        "preparing": tr("The connection is being prepared. The code appears in the panel when it is ready."),
        "connect": tr("The connection could not be started. Check the internet connection, then try again."),
        "own_setup": tr("Your own address is not set up completely. Finish it in the panel, then start again."),
        "own_kept": tr("This computer receives through your own address, and it stays so. Change it in the panel if "
                       "you want another way."),
        "gps_other": tr("The GPS is already connected another way. Disconnect it in the panel first."),
        "unavailable": tr("This tool is not available in this window. Restart Biruni, then try again."),
        "opened": tr("The window is open. Nothing is sent until you finish there."),
        "waiting": tr("Your request was sent. Wait until the host accepts you."),
        "join_later": tr("You were let in. Open the room from the message at the top when you are ready."),
        "in_room": tr("This project is already in a room. Leave it before you join another."),
        "need_room": tr("Open or join a room first: the files carry the changes of that room."),
        "drive_folder": tr("The room is open, but its folder in Google Drive was not made. Make it from the room "
                           "panel."),
        "no_history": tr("Choose a layer whose history is kept, then try again, or hand over the whole project."),
        "drawing": tr("Finish drawing the zone on the map, then create the card in the window."),
        "no_dashboard": tr("This project has no dashboard yet. Make one first."),
        "paused": tr("It is paused: the link does not open it now. Resume it from the window."),
        "file_open": tr("The file is open in another program. Close it and try again."),
    }


REASONS = ("cancelled", "unsaved", "no_layers", "error", "unknown", "offline", "no_relay", "signin", "denied", "scope",
           "full", "forbidden", "gone", "busy", "refused", "too_large", "daily_limit", "too_soon", "p2pfail", "door",
           "port", "no_network", "preparing", "connect", "own_setup", "own_kept", "gps_other", "unavailable", "opened",
           "waiting", "join_later", "in_room", "need_room", "drive_folder", "no_history", "drawing", "no_dashboard",
           "paused", "file_open")


def _text_reason(text):
    text = str(text or "").strip()
    if not text:
        return "unknown"
    for english, reason in SIGNALS:
        for known in (tr(english), english):
            pattern = ".+?".join(re.escape(part) for part in re.split(r"\{[a-z_]*\}", known))
            if re.fullmatch(pattern, text, re.DOTALL):
                return reason
    return "unknown"


def reason_of(signal):
    """-> the reason key of a signal of an old tool: an event (dict or its type), an error code, an exception with a
    ``code``, or a sentence the tool showed. What is not known is "unknown" (a truthful general sentence)."""
    if isinstance(signal, dict):
        signal = signal.get("type") or signal.get("error")
    code = getattr(signal, "code", None)
    if isinstance(code, str):
        return _CODES.get(code, "refused")
    if isinstance(signal, PermissionError):
        return "file_open"
    if isinstance(signal, BaseException):
        return "error"
    if signal in _CODES:
        return _CODES[signal]
    return _text_reason(signal)


def sentence(reason):
    """-> the sentence shown for it."""
    table = _sentences()
    return table.get(reason) or table["unknown"]
