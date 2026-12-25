"""Every sentence of the three doors, in one place so they can be read and corrected here.

English through tr(); the other languages are in i18n. Functions, not constants: the language can change while the
program runs. No sentence names a relay, a tunnel, a bridge, a mailbox, a Worker or a shard."""
from ..i18n import tr


def door(door_id):
    """-> (title, hint)"""
    return {
        "field": (tr("Field and phone"), tr("My own phone, or a surveyor working outside.")),
        "team": (tr("My colleagues"), tr("People who work with Biruni on the same project.")),
        "client": (tr("A client or the public"), tr("People who only look. They need nothing but a browser.")),
    }[door_id]


def purpose(pid):
    """-> (title, hint)"""
    return {
        "f_receive": (tr("Receive photos, forms and positions from the field"),
                      tr("Surveyors send from their phones to this computer.")),
        "f_vehicles": (tr("Follow vehicles"), tr("See where the drivers' phones are.")),
        "f_gps": (tr("Use my phone as the GPS of this computer"), tr("The map follows where you stand.")),
        "f_edit": (tr("Give a surveyor layers to edit in the field"), tr("A package that opens in QField.")),
        "f_show": (tr("Show my map on a phone"), tr("A map that opens from a link.")),
        "f_beside": (tr("A phone beside me (same Wi-Fi)"), tr("Phone tools on one page, on the office network only.")),
        "f_own": (tr("Receive through my own address"), tr("For an office that has its own web address.")),
        "f_org": (tr("Receive through my organisation's server"), tr("For an office with a server of its own.")),
        "f_codes": (tr("A separate code for each surveyor"), tr("One code can be cancelled without the others.")),
        "t_together": (tr("Work together on the same layers"), tr("Everyone sees the others' changes.")),
        "t_join": (tr("Join a colleague's room"), tr("With the code your colleague gives you.")),
        "t_copy": (tr("Give a colleague a copy to edit and return"), tr("The changes come back into your project.")),
        "t_review": (tr("Ask a colleague to review my work"), tr("A page to comment on, and the comments come back.")),
        "t_whole": (tr("Hand over the whole project"), tr("One file with everything in it.")),
        "c_link": (tr("Send a map that opens from a link"), tr("Opens on any phone or computer.")),
        "c_live": (tr("Show my map live, now"), tr("They see what you see while you work.")),
        "c_numbers": (tr("Show numbers and charts"), tr("A dashboard of the project.")),
        "c_comments": (tr("Get their comments on a map"), tr("They write on the map and send the comments back.")),
        "c_sales": (tr("A sales page for plots or units"), tr("Prices and status on a map.")),
        "c_deliver": (tr("Official delivery of files"), tr("Certificates, seals and checks before handing over.")),
    }[pid]


def way(wid):
    """-> (title, how it goes, what the other side does (at most three), what stays after Biruni closes)"""
    scan = (tr("Opens the phone camera and scans the code."), tr("Allows camera and location when asked."))
    later = tr("Phones keep their items and send them when this project is open again.")
    file_stays = tr("The file stays with whoever has it.")
    opens_file = (tr("Opens the file they received in a browser."),)
    return {
        "fp_keep": (tr("The connection you saved"),
                    tr("The surveyor's phone sends here the same way as before; codes already scanned keep working."),
                    scan + (tr("Works; items are sent when there is signal."),), later),
        "fp_bridge": (tr("Phone anywhere"),
                      tr("The surveyor scans one code, once. After that, photos, forms and positions come here from any "
                         "network."),
                      scan + (tr("Works; items are sent when there is signal."),), later),
        "fp_local": (tr("A phone on the same Wi-Fi"),
                     tr("The phone sends straight to this computer while both are on the same Wi-Fi or hotspot."),
                     (tr("Joins the same Wi-Fi as this computer."),) + scan, later),
        "fleet_start": (tr("Vehicle tracking"),
                        tr("Each driver scans one code; the phones then report where the vehicles are."),
                        scan + (tr("Keeps the page open while driving."),), later),
        "gps_bridge": (tr("Phone as GPS"),
                       tr("Your phone's position becomes the GPS of this computer, on any network."),
                       scan, tr("The connection ends when Biruni is closed.")),
        "qfield": (tr("A package for QField"),
                   tr("Biruni makes a folder with the layers and a base map; you carry it to the phone."),
                   (tr("Copies the folder to the phone."), tr("Opens it in the QField app."),
                    tr("Sends the folder back when done.")), file_stays),
        "phone_beside": (tr("The phone page on this network"),
                         tr("One page with the phone tools of this computer, on the same Wi-Fi only."),
                         (tr("Joins the same Wi-Fi as this computer."), tr("Opens the phone camera and scans the code.")),
                         tr("It stops when Biruni is closed.")),
        "fp_own_address": (tr("My own address"),
                           tr("Phones connect through a web address that belongs to your office."), scan, later),
        "fp_org_server": (tr("My organisation's server"),
                          tr("Phones connect through your organisation's own server."), scan, later),
        "surveyor_codes": (tr("A code for each surveyor"),
                           tr("Every surveyor gets a code of their own, which can be cancelled alone."), scan, later),
        "room_show": (tr("The open room"), tr("This project is already in a team room. It opens as it is."), (),
                      tr("The room opens again with this project.")),
        "room_drive": (tr("A room in Google Drive"),
                       tr("Biruni makes a room inside your Google Drive folder. Changes reach the others shortly, also "
                          "while your computer is off."),
                       (tr("Accepts the folder you share in Google Drive and keeps it available offline."),
                        tr("In Biruni: My colleagues, then Join a colleague's room."),
                        tr("Types the room code you give by phone, never inside Google Drive.")),
                       tr("The room opens again with this project; the folder stays shared in Google Drive.")),
        "room_direct": (tr("A room on this computer"),
                        tr("This computer holds the room. Changes arrive at once while it stays on."),
                        (tr("In Biruni: My colleagues, then Join a colleague's room."),
                         tr("Types the room code you give them.")),
                        tr("The room opens again with this project.")),
        "room_files": (tr("Changes as files, without internet"),
                       tr("Open a room, then send the changes as files by any means you have."),
                       (tr("Joins the room once with its code."), tr("Loads the file you give them."),
                        tr("Sends their changes back the same way.")),
                       tr("The files stay with whoever has them.")),
        "room_join": (tr("Join with a code"), tr("Type the code your colleague gave you; the map comes to this computer."),
                      (tr("Keeps the room open while you join."),), tr("The room opens again with this project.")),
        "copy_ticket": (tr("A copy that comes back"),
                        tr("Biruni makes a copy and remembers its state, so only what was changed comes back."),
                        (tr("Opens the file in Biruni."), tr("Edits it."), tr("Sends the file back to you.")), file_stays),
        "copy_plain": (tr("A copy of the layers"),
                       tr("Biruni makes a copy that a colleague edits and returns."),
                       (tr("Opens the file in Biruni."), tr("Edits it."), tr("Sends the file back to you.")), file_stays),
        "package_zip": (tr("The project as one file"),
                        tr("Biruni puts the whole project in one ZIP file, after showing what goes in."),
                        (tr("Unpacks the file."), tr("Opens the project in Biruni.")), file_stays),
        "review_page": (tr("A page to comment on"),
                        tr("Biruni makes one page with your map; comments are written on it and sent back as a file."),
                        (tr("Opens the page in a browser."), tr("Writes the comments on the map."),
                         tr("Sends you the comments file.")), file_stays),
        "pub_drive": (tr("A locked map with a link"),
                      tr("Biruni locks the chosen layers into one file, puts it in your own Google Drive and gives you "
                         "a link."),
                      (tr("Opens the link. Nothing to install."),),
                      tr("The map stays online until you pause or remove it.")),
        "pub_file": (tr("A locked map file"),
                     tr("Biruni locks the chosen layers into one file that you send yourself, with a link that unlocks "
                        "it."),
                     (tr("Opens the link."), tr("Chooses the file you sent.")), file_stays),
        "web_file": (tr("One page file"), tr("Biruni writes your map into one HTML file that you send yourself."),
                     opens_file, file_stays),
        "live_view": (tr("Live, while Biruni is open"),
                      tr("Viewers see your map as it is now, while Biruni and this project are open. On some mobile "
                         "networks it does not connect; then send a map link instead."),
                      (tr("Opens the link or scans the code."), tr("Waits until you let them in.")),
                      tr("The link stops working when Biruni or the project is closed.")),
        "dash_publish": (tr("A published dashboard"),
                         tr("Biruni locks the dashboard into a file in your own Google Drive and gives you a link."),
                         (tr("Opens the link. Nothing to install."),),
                         tr("The dashboard stays online until you pause or remove it.")),
        "dash_live": (tr("A live dashboard"),
                      tr("Viewers see the numbers from this computer while the dashboard panel is open."),
                      (tr("Opens the link of the card you give them."),),
                      tr("It stops when the dashboard panel or Biruni is closed.")),
        "dash_make": (tr("Make a dashboard first"),
                      tr("This project has no dashboard yet. Make one; nothing is sent while you do."), (),
                      tr("The dashboard is kept with the project.")),
        "sales_page": (tr("A sales page file"),
                       tr("Biruni writes one page with the plots or units, their prices and their status."),
                       opens_file, file_stays),
        "delivery_list": (tr("Delivery tools"),
                          tr("Choose the certificate, mark, seal or check you need before you hand files over."), (),
                          file_stays),
    }[wid]


def who_can(cls, way_id=""):
    """Who can open what leaves, by class (model.WHO_CAN). What of the photos is locked: ``photos_lines``."""
    if way_id == "live_view" and cls == "link":
        return tr("Anyone who has the link can see the map while Biruni is open; a link can be passed on.")
    if way_id == "dash_live":
        return tr("Anyone who has the link of a card can open it while the dashboard is shared; a card can be "
                  "cancelled from 'What is shared now'.")
    return {
        "code": tr("Whoever holds the code can send to you."),
        "members": tr("Only members you accept, who also have the room code."),
        "approved": tr("Only the people you let in, one by one, while Biruni is open."),
        "link_code": tr("Whoever has the link and types the code shown at that moment can see the map, while Biruni "
                        "is open."),
        "link": tr("Anyone who has the link can open it; a link can be passed on. You can pause or remove it later "
                   "from 'What is shared now'."),
        "file": tr("This makes a file. Whoever gets the file can open it, and a file that has left cannot be taken "
                   "back."),
    }[cls]


def photos_lines(plain, others, drive, mailbox, own_address):
    """-> [(kind, sentence)] about the photos a phone sends, from the office's own settings. kind "photos", or
    "open_photos" for a place where others can see them."""
    if not plain:
        if others:
            return [("photos", tr("Each photo is locked on the phone: this computer and the {n} others the office "
                                  "added for backup or emergency can open it.").format(n=others))]
        return [("photos", tr("Each photo is locked on the phone: only this computer can open it."))]
    out = [("photos", tr("Photos are sent as normal pictures, not locked (the office's choice)."))]
    if drive:
        out.append(("open_photos", tr("Anyone who can open the office's Google Drive folder can see the photos sent "
                                      "through it, with their location and notes.")))
    if mailbox:
        out.append(("open_photos", tr("Photos waiting in your organisation's online storage can be seen by whoever "
                                      "manages it.")))
    if own_address:
        out.append(("open_photos", tr("They pass through the company that serves your own address, and it can read "
                                      "them.")))
    return out


def columns_line(all_columns, columns, layers):
    """The line about personal columns; "" when none is marked."""
    if not columns:
        return ""
    if all_columns:
        return tr("This copy holds every column, also the {n} you marked personal.").format(n=columns)
    return tr("Columns you marked personal are left out ({n} in {m} layers).").format(n=columns, m=layers)


def why_not(need):
    """Why a way was not chosen, by the name of the fact it needs."""
    return {
        "fp_away": tr("No connection from anywhere is saved yet."),
        "fp_near": tr("The saved connection is kept, so that codes already scanned keep working."),
        "room": tr("This project is not in a room."),
        "drive_desktop": tr("Google Drive is not installed on this computer."),
        "lan": tr("This computer has no network."),
        "r4": tr("This version cannot yet remember the state of a copy."),
        "pub_online": tr("Publishing to Google Drive is switched off."),
        "has_dashboard": tr("Make a dashboard first"),
    }.get(need, "")


def ask_switch_to_anywhere():
    return tr("Phones now connect only on the office Wi-Fi. They will connect from anywhere instead, and phones "
              "linked before must scan the new code. Go on?")


def ask_switch_to_nearby():
    return tr("Phones will connect only on the same Wi-Fi, and phones linked from elsewhere must scan the new code. "
              "Go on?")


def ask_unlocked_file():
    return tr("This file is not locked: whoever gets it can open it. Go on?")


def unreadable():
    return tr("This part could not be read")
