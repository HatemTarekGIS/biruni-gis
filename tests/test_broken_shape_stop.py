"""A tool that stops at a broken shape must not leave the program hanging or dead.

QGIS 4.2.3: a ``for`` over a processing source let the engine's C++ exception through the interpreter; the next tool
that refused its input (convert heights, export track on polygons) then never came back. The steps run in a child
process with a time limit, because the fault kills or freezes the process that has it."""
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BOW = "POLYGON((500000 3300000,500050 3300050,500050 3300000,500000 3300050,500000 3300000))"


def child(step):
    sys.path.insert(0, HERE)
    from qgis.core import Qgis, QgsProcessingException, QgsProcessingFeatureSource

    from tool_check_lib import context, layer, processing, square

    poly = layer("poly", [BOW, square(500010, 3300000, 50)])
    other = layer("other", [square(500010, 3300010, 50)])

    def strict():
        made = context()
        made.setInvalidGeometryCheck(Qgis.InvalidGeometryCheck.AbortOnInvalid)
        return made

    def say(*words):
        print("CHILD", *[str(w).replace("\n", " ") for w in words], flush=True)

    def run(name, **parameters):
        try:
            processing.run(name, parameters, context=strict())
            say(name, "done")
        except QgsProcessingException as error:
            say(name, "refused", error)

    if step == "iterate":
        ctx = strict()
        source = QgsProcessingFeatureSource(poly, ctx)
        for how in (lambda: [f for f in source.getFeatures()], lambda: list(source.getFeatures())):
            try:
                how()
                say("read everything")
            except QgsProcessingException as error:
                say("stopped", error)
        say("values", sum(1 for _ in other.getFeatures()))
    else:
        run("biruni:arabicjoin", INPUT=poly, FIELD="n", JOIN=other, JOIN_FIELD="n", OUTPUT="TEMPORARY_OUTPUT",
            REVIEW="TEMPORARY_OUTPUT")
        run(step, INPUT=poly, OUTPUT="TEMPORARY_OUTPUT")
    say("END")
    os._exit(0)


def told(step):
    try:
        done = subprocess.run([sys.executable, os.path.abspath(__file__), "child", step], capture_output=True,
                              timeout=90, encoding="utf-8", errors="replace")
        lines = [line[6:] for line in done.stdout.splitlines() if line.startswith("CHILD ")]
        return lines, done.returncode, done.stderr[-600:]
    except subprocess.TimeoutExpired:
        return [], "time limit", ""


def main():
    failed = 0

    def check(name, good, got):
        nonlocal failed
        failed += not good
        print("ok  " if good else "FAIL", name, "" if good else got)

    lines, code, err = told("iterate")
    check("a for loop and list() stop at the broken shape with a Python error",
          [line.split()[0] for line in lines] == ["stopped", "stopped", "values", "END"], (lines, code, err))
    for name, sentence in (("biruni:convertheights", "choose the height field"),
                           ("biruni:exporttrack", "Only point and line layers")):
        lines, code, err = told(name)
        check(name + " on polygons answers after another tool stopped at a broken shape",
              len(lines) == 3 and lines[0].startswith("biruni:arabicjoin refused") and "invalid geometr" in lines[0].lower() and sentence in lines[1]
              and lines[2] == "END", (lines, code, err))
    print("FAILED" if failed else "ALL PASS", failed or "")
    sys.stdout.flush()
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "child":
        child(sys.argv[2])
    main()
