"""Two savings while the program opens, both measured with BIRUNI_PROFILE_PLAIN=gap (see devtools).

The Processing plugin of the engine reads all its settings from the disk again after each of its providers (seven
times, about 4,500 reads); while the program opens, each setting is read once. MetaSearch, a catalogue client of the
engine, brings a web service library with it at every start: it is off until the user switches it on in Plugins.
"""

from qgis.core import QgsApplication, QgsSettings

METASEARCH = "PythonPlugins/MetaSearch"
DONE = "biruni/metasearch-off-once"
DXF_DONE = "biruni/dxf-letters-once"


class ReadOnce:
    """ProcessingConfig.readSettings reads each setting once, until stop()."""

    def __init__(self):
        from processing.core.ProcessingConfig import ProcessingConfig

        self.config, self.read = ProcessingConfig, {}
        self.old = ProcessingConfig.__dict__["readSettings"]
        ProcessingConfig.readSettings = staticmethod(self.read_new)

    def read_new(self):
        for setting in list(self.config.settings.values()):
            if id(setting) not in self.read:
                self.read[id(setting)] = setting     # the object is kept, so its id is not given to another one
                setting.read()

    def stop(self):
        if self.config is not None:
            self.config.readSettings = self.old
            self.config, self.read = None, {}


def metasearch_off_once():
    """Once in a profile; a user who switches the plugin on afterwards keeps it."""
    s = QgsSettings()
    if not s.value(DONE, False, type=bool):
        s.setValue(DONE, True)
        s.setValue(METASEARCH, False)


def dxf_letters_once():
    """The engine writes DXF files in the Western code page, where Arabic becomes question marks: the code page of the
    interface's language, once in a profile (the export window still offers the others)."""
    s = QgsSettings()
    if s.value(DXF_DONE, False, type=bool):
        return
    s.setValue(DXF_DONE, True)
    page = {"ar": "CP1256", "fa": "CP1256", "tr": "CP1254"}.get(QgsApplication.locale().split("_")[0])
    if page:
        s.setValue("qgis/lastDxfEncoding", page)


def install():
    metasearch_off_once()
    dxf_letters_once()
    return ReadOnce()
