r"""Computers named in a received project that this one has never been told to trust.

Windows signs in by itself to any ``\\server`` a program opens, and so do some database drivers: a project from a
stranger could collect that sign-in just by being opened. So a shared folder or a database on a computer outside the
office is not contacted until the user has allowed that computer once.

Outside means a name with a dot or a public address. A plain name (``\\server``), a private address, this computer's
own domain and the names that exist only inside networks are the office's: nothing is asked for them. Web addresses
(http, https) are left alone, because no sign-in is sent to them.
"""
import ipaddress
import os
import re
from urllib.parse import unquote

from qgis.core import QgsSettings

KEY = "biruni/places/allowed"
MOST = 500                      # remembered computers
_INSIDE = (".local", ".lan", ".internal", ".intranet", ".corp", ".home", ".home.arpa", ".localdomain", ".private")
_TAIL = re.compile(r"\||\ssql=")                     # after it come filters, whose text may look like a path
_SHARE = re.compile(r"\\\\([^\\/:*?\"'<>|\s&;]+)[\\/]+[^\\/\s]|(?:(?<![:\w/\\])|(?<=file:)|(?<=file://)|(?<=file:///))//"
                    r"([^\\/:*?\"'<>|\s&;]+)/+[^\\/\s]")
_DB = re.compile(r"(?:^|[\s:;,])(?:host|hostaddr|server|data source|addr|address)\s*=\s*(?:'([^']*)'|\"([^\"]*)\"|([^\s;|]+))", re.I)
_IS_DB = re.compile(r"^(?:PG|MySQL|MSSQL|OCI|HANA|ODBC|MongoDB(?:v3)?|AMIGOCLOUD):|(?:^|\s)(?:dbname|table|service|driver)\s*=", re.I)
_DB_FOLDERS = (("PostgreSQL", "host"), ("MSSQL", "host"), ("Oracle", "host"), ("HANA", "host"))


def database(source):
    """Whether ``source`` (as the project holds it) opens a database on a server."""
    head = _TAIL.split(source, maxsplit=1)[0]
    return bool(_IS_DB.search(head)) and not re.search(r"(?:^|[\s&?])url\s*=", head, re.I)


def outside(host):
    """Whether ``host`` can be somebody else's computer."""
    host = host.strip().strip("[]").rstrip(".").lower().split("@", 1)[0]
    if not host or host == "localhost":
        return False
    if host.endswith(".ipv6-literal.net"):
        host = host[:-len(".ipv6-literal.net")].split("s", 1)[0].replace("-", ":")
    try:
        ip = ipaddress.ip_address(host)
        return not (ip.is_private or ip.is_loopback or ip.is_link_local)
    except ValueError:
        pass
    if re.fullmatch(r"(?:0x[0-9a-f]+|\d+)(?:\.(?:0x[0-9a-f]+|\d+)){0,3}", host):      # an address written another way
        return True
    if "." not in host or host.endswith(_INSIDE):
        return False
    domain = os.environ.get("USERDNSDOMAIN", "").lower()
    return not (domain and (host == domain or host.endswith("." + domain)))


def _bare(host):
    return host.strip().strip("[]").rstrip(".").lower().split("@", 1)[0]


def named(source):
    """The outside computers a layer's source, or another path of a project, would contact with a sign-in."""
    head = _TAIL.split(source, maxsplit=1)[0]
    if "%5C%5C" in head or "%5c%5c" in head:
        head = unquote(head)
    found = {m.group(1) or m.group(2) for m in _SHARE.finditer(head)}
    if database(head):
        for m in _DB.finditer(head):
            for one in re.split(r",", next(g for g in m.groups() if g is not None)):
                one = re.sub(r"^(?:tcp|np|lpc|admin):", "", one.strip(), flags=re.I).split("\\", 1)[0]
                if one.count(":") == 1:                      # host:port
                    one = one.split(":", 1)[0]
                if one and not one.isdigit():                # "server,1433": the port
                    found.add(one)
    return {_bare(h) for h in found if outside(h)}


def _connections():
    """Servers of the connections the user saved in the program."""
    s, out = QgsSettings(), set()
    for folder, key in _DB_FOLDERS:
        s.beginGroup(folder + "/connections")
        try:
            for name in s.childGroups():
                out.add(_bare(re.split(r"[,\\]", str(s.value(f"{name}/{key}") or ""))[0]))
        finally:
            s.endGroup()
    return out - {""}


def allowed():
    got = QgsSettings().value(KEY) or []
    return set(got if isinstance(got, (list, tuple)) else [str(got)])


def allow(hosts):
    known = QgsSettings().value(KEY) or []
    known = list(known if isinstance(known, (list, tuple)) else [str(known)])
    QgsSettings().setValue(KEY, [h for h in known if h not in hosts][-(MOST - len(hosts)):] + sorted(hosts))


def strange(source, project_file=""):
    """The computers in ``source`` nobody allowed yet. The one the project itself was opened from is allowed: it has
    been contacted already."""
    found = named(source)
    if not found:
        return set()
    return found - allowed() - _connections() - (named(project_file) if project_file else set())
