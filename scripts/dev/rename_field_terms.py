"""Neutralize field-member, job, reference, and office wording in Biruni GIS.

Sits outside app/plugins/biruni so publish_update.py never ships it.
All renames, additions, removals, and per-language translations are spelled out
explicitly (no regex over translations).

Usage:
    python scripts/dev/rename_field_terms.py --apply-json
    python scripts/dev/rename_field_terms.py --apply-code
    python scripts/dev/rename_field_terms.py --verify
"""
import argparse
import ast
import json
import os
import re
import subprocess
import sys

REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
PLUGIN_DIR = os.path.join(REPO_ROOT, "app", "plugins", "biruni")
I18N_DIR = os.path.join(PLUGIN_DIR, "i18n")
EXTRACTOR = os.path.join(REPO_ROOT, "scripts", "extract_strings.py")

LANGS = ("ar", "es", "fa", "fr", "pt_BR", "tr")

# ---------------------------------------------------------------------------
# 1. Key renames (28 Category A + 1 Coordinator office placeholder = 29)
# ---------------------------------------------------------------------------
RENAME = {
    (
        "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
        "then enter its password. The replacement PC now has the same office identity and QR codes, "
        "so surveyors do not need to scan a new code."
    ): (
        "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
        "then enter its password. The replacement PC now has the same office identity and QR codes, "
        "so field members do not need to scan a new code."
    ),
    (
        "A web page cannot send positions while the phone is locked or the page is closed. "
        "You will see the time each surveyor was last seen."
    ): (
        "A web page cannot send positions while the phone is locked or the page is closed. "
        "You will see the time each field member was last seen."
    ),
    "Any surveyor": "Any field member",
    "Check keys, second copy, surveyor queues, account owners and print the emergency sheet.": (
        "Check keys, second copy, field member queues, account owners and print the emergency sheet."
    ),
    "Create or show a personal QR code with a secret key for one surveyor.": (
        "Create or show a personal QR code with a secret key for one field member."
    ),
    "Each surveyor must use their own personal QR code": (
        "Each field member must use their own personal QR code"
    ),
    "Invalid or replaced surveyor QR code": "Invalid or replaced field member QR code",
    "New QR code for this surveyor": "New QR code for this field member",
    (
        "Office folder: {path}. Share it with each surveyor's Google account as Editor "
        "(right-click → Google Drive → Share, or from drive.google.com). "
        "The surveyor then chooses it once on the phone."
    ): (
        "Office folder: {path}. Share it with each field member's Google account as Editor "
        "(right-click → Google Drive → Share, or from drive.google.com). "
        "The field member then chooses it once on the phone."
    ),
    "Once a photo is on this computer, its copy in the surveyor's Google Drive:": (
        "Once a photo is on this computer, its copy in the field member's Google Drive:"
    ),
    "One QR code for all surveyors (each writes their name)": (
        "One QR code for all field members (each writes their name)"
    ),
    "Per-surveyor QR mode: each surveyor needs their own QR code (Surveyor QR code…).": (
        "Per-member QR mode: each field member needs their own QR code (Field member QR code…)."
    ),
    "Per-surveyor overrides (personal QR codes)": "Per-member overrides (personal QR codes)",
    "Repeating item (surveyor adds in the field)": "Repeating item (added in the field)",
    "Select a surveyor in the list first.": "Select a field member in the list first.",
    "Select a surveyor with a device ID in the list first.": (
        "Select a field member with a device ID in the list first."
    ),
    "Separate QR code per surveyor (verified identity & instant revoke)": (
        "Separate QR code per field member (verified identity & instant revoke)"
    ),
    "Set tracking mode, work hours, and per-surveyor or per-job tracking rules.": (
        "Set tracking mode, work hours, and per-member or per-job tracking rules."
    ),
    "Surveyor QR code revoked": "Field member QR code revoked",
    "Surveyor QR code…": "Field member QR code…",
    "Surveyor name:": "Field member name:",
    "Surveyor: {name}": "Field member: {name}",
    "Surveyors": "Field members",
    (
        "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
        "photos still on their way can never be opened and every surveyor must scan a new code. "
        "The backup is one small file locked with a strong password; keep it away from this computer."
    ): (
        "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
        "photos still on their way can never be opened and every field member must scan a new code. "
        "The backup is one small file locked with a strong password; keep it away from this computer."
    ),
    "Through the surveyor's own Google Drive, synced to this computer.": (
        "Through the field member's own Google Drive, synced to this computer."
    ),
    "Unified surveyor name:": "Unified field member name:",
    (
        "With this on, phones may send this project's photos through Google Drive.\n\n"
        "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
        "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
        "hidden.\n\n"
        "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
        "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
        "counts against the storage of, the surveyor's Google account. If this project's data must stay in the "
        "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
        "This is for this project only; it stays off for every other project."
    ): (
        "With this on, phones may send this project's photos through Google Drive.\n\n"
        "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
        "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
        "hidden.\n\n"
        "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
        "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
        "counts against the storage of, the field member's Google account. If this project's data must stay in the "
        "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
        "This is for this project only; it stays off for every other project."
    ),
    "goes to the bin when the surveyor taps “Free space”": (
        "goes to the bin when the field member taps “Free space”"
    ),
    # Coordinator decision #2: health/dialog.py:114
    "Engineering office or organisation name": "Office or organisation name",
}

# New keys added while keeping the old shared keys ("Surveyor", "Deed number")
ADD = (
    ("Field member", "Surveyor"),
    ("Reference no.", "Deed number"),
)

# Sole-use key replaced by existing tr("Office") in capture_report.py:666
DROP = ("Engineering survey office",)

# ---------------------------------------------------------------------------
# 2. Explicit per-language translations (all 6 languages)
# ---------------------------------------------------------------------------
VALUES = {
    "ar": {
        # Added keys
        "Field member": "العضو الميداني",
        "Reference no.": "رقم المرجع",
        # Renamed Category A + office placeholder
        (
            "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
            "then enter its password. The replacement PC now has the same office identity and QR codes, "
            "so field members do not need to scan a new code."
        ): (
            "2. افتح «صور الميدان» ← «استعادة المفتاح…» واختر ملف النسخة الاحتياطية للمفاتيح (.biruni-key)، "
            "ثم أدخل كلمة المرور. سيحصل الحاسوب البديل على هوية المكتب ورموز QR نفسها، "
            "فلا يحتاج الأعضاء الميدانيون إلى مسح رمز جديد."
        ),
        (
            "A web page cannot send positions while the phone is locked or the page is closed. "
            "You will see the time each field member was last seen."
        ): (
            "لا تستطيع صفحة الويب إرسال المواقع عندما يكون الهاتف مقفلًا أو الصفحة مغلقة. "
            "سترى وقت آخر ظهور لكل عضو ميداني."
        ),
        "Any field member": "أي عضو ميداني",
        "Check keys, second copy, field member queues, account owners and print the emergency sheet.": (
            "فحص المفاتيح والنسخة الثانية وطوابير الأعضاء الميدانيين وملّاك الحسابات وطباعة ورقة الطوارئ."
        ),
        "Create or show a personal QR code with a secret key for one field member.": (
            "إنشاء أو عرض رمز QR شخصي بمفتاح سري خاص بعضو ميداني واحد."
        ),
        "Each field member must use their own personal QR code": (
            "يجب على كل عضو ميداني استخدام رمز QR الشخصي الخاص به"
        ),
        "Invalid or replaced field member QR code": (
            "رمز QR للعضو الميداني غير صالح أو تم استبداله"
        ),
        "New QR code for this field member": "رمز QR جديد لهذا العضو الميداني",
        (
            "Office folder: {path}. Share it with each field member's Google account as Editor "
            "(right-click → Google Drive → Share, or from drive.google.com). "
            "The field member then chooses it once on the phone."
        ): (
            "مجلد المكتب: {path}. قم بمشاركته بصلاحية «محرر» مع حساب Google الخاص بكل عضو ميداني "
            "(انقر بزر الماوس الأيمن → Google Drive → مشاركة، أو من drive.google.com). "
            "بعد ذلك يختاره العضو الميداني مرة واحدة على الهاتف."
        ),
        "Once a photo is on this computer, its copy in the field member's Google Drive:": (
            "بمجرد وجود الصورة على هذا الحاسوب، فإن نسختها في Google Drive الخاص بالعضو الميداني:"
        ),
        "One QR code for all field members (each writes their name)": (
            "رمز QR واحد لجميع الأعضاء الميدانيين (يكتب كل عضو اسمه)"
        ),
        "Per-member QR mode: each field member needs their own QR code (Field member QR code…).": (
            "وضع رمز QR لكل عضو: يحتاج كل عضو ميداني إلى رمزه الخاص (رمز QR لعضو ميداني…)."
        ),
        "Per-member overrides (personal QR codes)": "تخصيص لكل عضو ميداني (رموز QR الشخصية)",
        "Repeating item (added in the field)": "عنصر متكرر (يُضاف في الميدان)",
        "Select a field member in the list first.": "اختر عضوًا ميدانيًا من القائمة أوّلًا.",
        "Select a field member with a device ID in the list first.": (
            "اختر عضوًا ميدانيًا له معرّف جهاز من القائمة أوّلًا."
        ),
        "Separate QR code per field member (verified identity & instant revoke)": (
            "رمز QR مستقل لكل عضو ميداني (توثيق الهوية وإلغاء فوري)"
        ),
        "Set tracking mode, work hours, and per-member or per-job tracking rules.": (
            "تحديد وضع التتبع وساعات العمل وقواعد التتبع لكل عضو ميداني أو لكل مهمة."
        ),
        "Field member QR code revoked": "تم إلغاء رمز QR الخاص بالعضو الميداني",
        "Field member QR code…": "رمز QR لعضو ميداني…",
        "Field member name:": "اسم العضو الميداني:",
        "Field member: {name}": "العضو الميداني: {name}",
        "Field members": "الأعضاء الميدانيون",
        (
            "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
            "photos still on their way can never be opened and every field member must scan a new code. "
            "The backup is one small file locked with a strong password; keep it away from this computer."
        ): (
            "مفاتيح هذا الحاسوب ليس لها نسخة احتياطية. إذا أُعيد تثبيت Windows أو تعطّل القرص "
            "فلن تُفتح أبدًا الصور التي ما زالت في الطريق، وسيضطر كل عضو ميداني إلى مسح رمز جديد. "
            "النسخة الاحتياطية ملف صغير واحد مقفل بكلمة مرور قوية؛ احفظه بعيدًا عن هذا الحاسوب."
        ),
        "Through the field member's own Google Drive, synced to this computer.": (
            "عبر Google Drive الخاص بالعضو الميداني، والمزامَن مع هذا الحاسوب."
        ),
        "Unified field member name:": "اسم العضو الميداني الموحّد:",
        (
            "With this on, phones may send this project's photos through Google Drive.\n\n"
            "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
            "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
            "hidden.\n\n"
            "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
            "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
            "counts against the storage of, the field member's Google account. If this project's data must stay in the "
            "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
            "This is for this project only; it stays off for every other project."
        ): (
            "عند تشغيل هذا الخيار، يمكن للهواتف إرسال صور هذا المشروع عبر Google Drive.\n\n"
            "تُشفَّر كل صورة، مع موقعها وملاحظاتها، على الهاتف لصالح هذا الحاسوب. ولا يمكن لـ Google أو لأي شخص "
            "يرى مجلد Drive فتحها. وقت الملف وحجمه ومعرّف الهاتف ليست مخفية.\n\n"
            "تُحفظ الملفات المشفرة في حساب Google الذي يسجل الهاتف الدخول به، على خوادم Google، والتي قد تكون "
            "خارج المملكة العربية السعودية. تُخزَّن الصور في مجلد المكتب، لكن كل ملف يكون مملوكًا لحساب Google "
            "الخاص بالعضو الميداني ويُحتسب من مساحة تخزينه. إذا كان يجب أن تبقى بيانات هذا المشروع داخل المملكة "
            "(لوائح GEOSA)، فاحصل على موافقة المسؤول أولًا.\n\n"
            "هذا الخيار لهذا المشروع فقط؛ ويبقى متوقفًا لكل مشروع آخر."
        ),
        "goes to the bin when the field member taps “Free space”": (
            "تُنقل إلى سلة المهملات عندما ينقر العضو الميداني على «إخلاء المساحة»"
        ),
        "Office or organisation name": "اسم المكتب أو المؤسسة",
        # Category C ({who})
        "Exported {n} photos for {who}.": "تم تصدير {n} صورة للعضو {who}.",
        "Issued a new QR code for {who}; their old QR code is now invalid.": (
            "تم إصدار رمز QR جديد للعضو {who}؛ وأصبح رمزه القديم ملغى."
        ),
        "No photos on the map for {who}.": "لا توجد صور على الخريطة للعضو {who}.",
        "QR code ready for {who}.": "رمز QR جاهز للعضو {who}.",
        # Category D (Jobs)
        "Capture Job Report": "تقرير مهمة التصوير",
        "Capture job": "مهمة التصوير",
        "Capture jobs": "مهام التصوير",
        "Close job": "إغلاق المهمة",
        "Complete every required item or give a reason before finishing.": (
            "أكمل كل بند مطلوب أو اذكر سبب التعذّر قبل إنهاء المهمة."
        ),
        "Create and manage capture jobs and checklist templates sent to the phones.": (
            "إنشاء وإدارة مهام التصوير وقوالب قوائم التحقق المرسلة إلى الهواتف."
        ),
        (
            "Create field jobs from a capture template. Open jobs are sent to the phones with the guide; "
            "each job keeps its own frozen copy of the template."
        ): (
            "أنشئ مهام ميدانية من قالب تصوير. تُرسل المهام المفتوحة إلى الهواتف مع الدليل؛ "
            "وتحتفظ كل مهمة بنسختها الثابتة من القالب."
        ),
        "Extra photo for this job": "صورة إضافية لهذه المهمة",
        "Finish job": "إنهاء المهمة",
        "Job ID": "معرّف المهمة",
        "Job data": "بيانات المهمة",
        "Job details": "بيانات المهمة",
        "Job finished on this phone": "أُنهيت المهمة على هذا الهاتف",
        "Job number": "رقم المهمة",
        "Job progress": "تقدّم المهمة",
        "Job questions": "أسئلة المهمة",
        "Job questions ({n})…": "أسئلة المهمة ({n})…",
        "Job title:": "عنوان المهمة:",
        "Jobs…": "المهام…",
        "New job": "مهمة جديدة",
        "New job…": "مهمة جديدة…",
        "No coordinates recorded for this job": "لا توجد إحداثيات مسجّلة لهذه المهمة",
        "No job (free photos)": "بلا مهمة (صور حرة)",
        "No open jobs.": "لا توجد مهام مفتوحة.",
        "Optional — defaults to the title question or job ID": (
            "اختياري — يُؤخذ تلقائياً من سؤال العنوان أو معرّف المهمة"
        ),
        "Per-open-job overrides": "تخصيص لكل مهمة مفتوحة",
        "Photos without an item during this job ({n})": "صور بلا بند أثناء هذه المهمة ({n})",
        "Reopen job": "إعادة فتح المهمة",
        "Too many open jobs to send to the phones (exceeds {kb} KB). Close finished jobs first.": (
            "عدد المهام المفتوحة كبير جداً للإرسال إلى الهواتف (يتجاوز {kb} كيلوبايت). أغلق المهام المنتهية أولاً."
        ),
        "Unknown job": "مهمة غير معروفة",
        "{n} jobs found.": "تم العثور على {n} مهمة.",
        "{n} open jobs ready for the phones.": "{n} مهام مفتوحة جاهزة للهواتف.",
    },
    "es": {
        "Field member": "Miembro de campo",
        "Reference no.": "N.º de referencia",
        (
            "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
            "then enter its password. The replacement PC now has the same office identity and QR codes, "
            "so field members do not need to scan a new code."
        ): (
            "2. Abra Fotos de campo → Restaurar clave… y elija el archivo de copia (.biruni-key); "
            "luego introduzca su contraseña. El equipo nuevo tendrá la misma identidad y los mismos códigos QR, "
            "por lo que los miembros de campo no tendrán que escanear un código nuevo."
        ),
        (
            "A web page cannot send positions while the phone is locked or the page is closed. "
            "You will see the time each field member was last seen."
        ): (
            "Una página web no puede enviar posiciones mientras el teléfono está bloqueado o la página está cerrada. "
            "Verá la hora en que se vio por última vez a cada miembro de campo."
        ),
        "Any field member": "Cualquier miembro de campo",
        "Check keys, second copy, field member queues, account owners and print the emergency sheet.": (
            "Comprobar las claves, la segunda copia, las colas de los miembros de campo, "
            "los propietarios de las cuentas e imprimir la hoja de emergencia."
        ),
        "Create or show a personal QR code with a secret key for one field member.": (
            "Crear o mostrar un código QR personal con clave secreta para un miembro de campo."
        ),
        "Each field member must use their own personal QR code": (
            "Cada miembro de campo debe usar su propio código QR personal"
        ),
        "Invalid or replaced field member QR code": (
            "Código QR de miembro de campo no válido o reemplazado"
        ),
        "New QR code for this field member": "Nuevo código QR para este miembro de campo",
        (
            "Office folder: {path}. Share it with each field member's Google account as Editor "
            "(right-click → Google Drive → Share, or from drive.google.com). "
            "The field member then chooses it once on the phone."
        ): (
            "Carpeta de la oficina: {path}. Compártala con la cuenta de Google de cada miembro de campo como Editor "
            "(clic derecho → Google Drive → Compartir, o desde drive.google.com). "
            "Luego el miembro de campo la elige una sola vez en el teléfono."
        ),
        "Once a photo is on this computer, its copy in the field member's Google Drive:": (
            "Una vez que una foto está en este equipo, su copia en el Google Drive del miembro de campo:"
        ),
        "One QR code for all field members (each writes their name)": (
            "Un código QR para todos los miembros de campo (cada uno escribe su nombre)"
        ),
        "Per-member QR mode: each field member needs their own QR code (Field member QR code…).": (
            "Modo QR por miembro: cada miembro de campo necesita su propio código QR "
            "(Código QR del miembro de campo…)."
        ),
        "Per-member overrides (personal QR codes)": (
            "Excepciones por miembro de campo (códigos QR personales)"
        ),
        "Repeating item (added in the field)": "Elemento repetible (añadido en campo)",
        "Select a field member in the list first.": (
            "Seleccione primero un miembro de campo en la lista."
        ),
        "Select a field member with a device ID in the list first.": (
            "Seleccione primero un miembro de campo con ID de dispositivo en la lista."
        ),
        "Separate QR code per field member (verified identity & instant revoke)": (
            "Código QR individual por miembro de campo (identidad verificada y revocación inmediata)"
        ),
        "Set tracking mode, work hours, and per-member or per-job tracking rules.": (
            "Configurar el modo de seguimiento, el horario laboral y las reglas por miembro de campo o por trabajo."
        ),
        "Field member QR code revoked": "Código QR del miembro de campo revocado",
        "Field member QR code…": "Código QR del miembro de campo…",
        "Field member name:": "Nombre del miembro de campo:",
        "Field member: {name}": "Miembro de campo: {name}",
        "Field members": "Miembros de campo",
        (
            "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
            "photos still on their way can never be opened and every field member must scan a new code. "
            "The backup is one small file locked with a strong password; keep it away from this computer."
        ): (
            "Las claves de este equipo no tienen copia. Si se reinstala Windows o falla el disco, "
            "las fotos aún en camino nunca podrán abrirse y cada miembro de campo tendrá que escanear un código nuevo. "
            "La copia es un pequeño archivo protegido con una contraseña fuerte; guárdelo lejos de este equipo."
        ),
        "Through the field member's own Google Drive, synced to this computer.": (
            "A través del propio Google Drive del miembro de campo, sincronizado con este equipo."
        ),
        "Unified field member name:": "Nombre unificado del miembro de campo:",
        (
            "With this on, phones may send this project's photos through Google Drive.\n\n"
            "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
            "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
            "hidden.\n\n"
            "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
            "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
            "counts against the storage of, the field member's Google account. If this project's data must stay in the "
            "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
            "This is for this project only; it stays off for every other project."
        ): (
            "Con esto activado, los teléfonos pueden enviar las fotos de este proyecto a través de Google Drive.\n\n"
            "Cada foto, con su ubicación y notas, se cifra en el teléfono para este equipo. Ni Google ni nadie que "
            "pueda ver la carpeta de Drive puede abrirla. La hora del archivo, su tamaño y el ID del teléfono no "
            "están ocultos.\n\n"
            "Los archivos cifrados se guardan en la cuenta de Google con la que inicia sesión el teléfono, en los "
            "servidores de Google, que pueden estar fuera de Arabia Saudita. Las fotos se almacenan en la carpeta de "
            "la oficina, pero cada archivo pertenece a la cuenta de Google del miembro de campo y consume su "
            "almacenamiento. Si los datos de este proyecto deben permanecer en el Reino (normas de GEOSA), obtenga "
            "primero la aprobación de quien corresponda.\n\n"
            "Esto es solo para este proyecto; permanece desactivado para cualquier otro proyecto."
        ),
        "goes to the bin when the field member taps “Free space”": (
            "va a la papelera cuando el miembro de campo toca “Liberar espacio”"
        ),
        "Office or organisation name": "Nombre de la oficina u organización",
        # Job consistency (2 "expediente" -> "trabajo")
        "Job data": "Datos del trabajo",
        "{n} jobs found.": "Se encontraron {n} trabajos.",
    },
    "fr": {
        "Field member": "Agent de terrain",
        "Reference no.": "N° de référence",
        (
            "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
            "then enter its password. The replacement PC now has the same office identity and QR codes, "
            "so field members do not need to scan a new code."
        ): (
            "2. Ouvrez Photos de terrain → Restaurer la clé… et choisissez le fichier de sauvegarde (.biruni-key), "
            "puis saisissez son mot de passe. L’ordinateur de remplacement possède maintenant la même identité et "
            "les mêmes codes QR ; les agents de terrain n’ont pas besoin de scanner un nouveau code."
        ),
        (
            "A web page cannot send positions while the phone is locked or the page is closed. "
            "You will see the time each field member was last seen."
        ): (
            "Une page web ne peut pas envoyer de positions lorsque le téléphone est verrouillé ou que la page est "
            "fermée. Vous verrez l’heure à laquelle chaque agent de terrain a été vu pour la dernière fois."
        ),
        "Any field member": "Tout agent de terrain",
        "Check keys, second copy, field member queues, account owners and print the emergency sheet.": (
            "Vérifier les clés, la deuxième copie, les files des agents de terrain, "
            "les propriétaires des comptes et imprimer la fiche d’urgence."
        ),
        "Create or show a personal QR code with a secret key for one field member.": (
            "Créer ou afficher un code QR personnel avec une clé secrète pour un agent de terrain."
        ),
        "Each field member must use their own personal QR code": (
            "Chaque agent de terrain doit utiliser son propre code QR personnel"
        ),
        "Invalid or replaced field member QR code": (
            "Code QR d'agent de terrain non valide ou remplacé"
        ),
        "New QR code for this field member": "Nouveau code QR pour cet agent de terrain",
        (
            "Office folder: {path}. Share it with each field member's Google account as Editor "
            "(right-click → Google Drive → Share, or from drive.google.com). "
            "The field member then chooses it once on the phone."
        ): (
            "Dossier du bureau : {path}. Partagez-le avec le compte Google de chaque agent de terrain en tant "
            "qu'Éditeur (clic droit → Google Drive → Partager, ou depuis drive.google.com). "
            "L'agent de terrain le choisit ensuite une fois sur le téléphone."
        ),
        "Once a photo is on this computer, its copy in the field member's Google Drive:": (
            "Une fois qu'une photo est sur cet ordinateur, sa copie dans le Google Drive de l'agent de terrain :"
        ),
        "One QR code for all field members (each writes their name)": (
            "Un seul code QR pour tous les agents de terrain (chacun écrit son nom)"
        ),
        "Per-member QR mode: each field member needs their own QR code (Field member QR code…).": (
            "Mode QR par agent : chaque agent de terrain a besoin de son propre code QR "
            "(Code QR de l'agent de terrain…)."
        ),
        "Per-member overrides (personal QR codes)": (
            "Exceptions par agent de terrain (codes QR personnels)"
        ),
        "Repeating item (added in the field)": "Élément répétitif (ajouté sur le terrain)",
        "Select a field member in the list first.": (
            "Sélectionnez d'abord un agent de terrain dans la liste."
        ),
        "Select a field member with a device ID in the list first.": (
            "Sélectionnez d'abord un agent de terrain avec un identifiant d'appareil dans la liste."
        ),
        "Separate QR code per field member (verified identity & instant revoke)": (
            "Code QR distinct par agent de terrain (identité vérifiée et révocation immédiate)"
        ),
        "Set tracking mode, work hours, and per-member or per-job tracking rules.": (
            "Définir le mode de suivi, les heures de travail et les règles par agent de terrain ou par mission."
        ),
        "Field member QR code revoked": "Code QR de l'agent de terrain révoqué",
        "Field member QR code…": "Code QR de l'agent de terrain…",
        "Field member name:": "Nom de l'agent de terrain :",
        "Field member: {name}": "Agent de terrain : {name}",
        "Field members": "Agents de terrain",
        (
            "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
            "photos still on their way can never be opened and every field member must scan a new code. "
            "The backup is one small file locked with a strong password; keep it away from this computer."
        ): (
            "Les clés de cet ordinateur ne sont pas sauvegardées. Si Windows est réinstallé ou si le disque tombe "
            "en panne, les photos encore en route ne pourront jamais être ouvertes et chaque agent de terrain devra "
            "scanner un nouveau code. La sauvegarde est un petit fichier verrouillé par un mot de passe fort ; "
            "gardez-le loin de cet ordinateur."
        ),
        "Through the field member's own Google Drive, synced to this computer.": (
            "Via le propre Google Drive de l'agent de terrain, synchronisé avec cet ordinateur."
        ),
        "Unified field member name:": "Nom unifié de l'agent de terrain :",
        (
            "With this on, phones may send this project's photos through Google Drive.\n\n"
            "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
            "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
            "hidden.\n\n"
            "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
            "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
            "counts against the storage of, the field member's Google account. If this project's data must stay in the "
            "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
            "This is for this project only; it stays off for every other project."
        ): (
            "Lorsque cette option est activée, les téléphones peuvent envoyer les photos de ce projet via Google Drive.\n\n"
            "Chaque photo, avec sa position et ses notes, est chiffrée sur le téléphone pour cet ordinateur. Ni Google "
            "ni quiconque pouvant voir le dossier Drive ne peut l'ouvrir. L'heure du fichier, sa taille et l'identifiant "
            "du téléphone ne sont pas masqués.\n\n"
            "Les fichiers chiffrés sont conservés dans le compte Google utilisé sur le téléphone, sur les serveurs de "
            "Google, qui peuvent se trouver hors d'Arabie saoudite. Les photos sont stockées dans le dossier du bureau, "
            "mais chaque fichier appartient au compte Google de l'agent de terrain et est décompté de son espace de "
            "stockage. Si les données de ce projet doivent rester dans le Royaume (règles de la GEOSA), obtenez d'abord "
            "l'approbation du responsable.\n\n"
            "Ceci s'applique uniquement à ce projet ; l'option reste désactivée pour tous les autres projets."
        ),
        "goes to the bin when the field member taps “Free space”": (
            "va dans la corbeille lorsque l'agent de terrain appuie sur “Libérer de l'espace”"
        ),
        "Office or organisation name": "Nom du bureau ou de l’organisation",
        # Job consistency (2 "dossier" -> "mission")
        "Job data": "Données de la mission",
        "{n} jobs found.": "{n} missions trouvées.",
    },
    "pt_BR": {
        "Field member": "Membro de campo",
        "Reference no.": "N.º de referência",
        (
            "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
            "then enter its password. The replacement PC now has the same office identity and QR codes, "
            "so field members do not need to scan a new code."
        ): (
            "2. Abra Fotos de campo → Restaurar chave… e escolha o arquivo de backup (.biruni-key); "
            "depois digite a senha. O novo PC terá a mesma identidade do escritório e os mesmos códigos QR, "
            "sem que os membros de campo precisem escanear um novo código."
        ),
        (
            "A web page cannot send positions while the phone is locked or the page is closed. "
            "You will see the time each field member was last seen."
        ): (
            "Uma página da web não pode enviar posições enquanto o celular estiver bloqueado ou a página estiver "
            "fechada. Você verá o horário em que cada membro de campo foi visto pela última vez."
        ),
        "Any field member": "Qualquer membro de campo",
        "Check keys, second copy, field member queues, account owners and print the emergency sheet.": (
            "Verificar chaves, segunda cópia, filas dos membros de campo, "
            "proprietários das contas e imprimir a folha de emergência."
        ),
        "Create or show a personal QR code with a secret key for one field member.": (
            "Criar ou mostrar um código QR pessoal com chave secreta para um membro de campo."
        ),
        "Each field member must use their own personal QR code": (
            "Cada membro de campo deve usar seu próprio código QR pessoal"
        ),
        "Invalid or replaced field member QR code": (
            "Código QR de membro de campo inválido ou substituído"
        ),
        "New QR code for this field member": "Novo código QR para este membro de campo",
        (
            "Office folder: {path}. Share it with each field member's Google account as Editor "
            "(right-click → Google Drive → Share, or from drive.google.com). "
            "The field member then chooses it once on the phone."
        ): (
            "Pasta do escritório: {path}. Compartilhe-a com a conta do Google de cada membro de campo como Editor "
            "(clique com o botão direito → Google Drive → Compartilhar, ou em drive.google.com). "
            "O membro de campo então a escolhe uma vez no telefone."
        ),
        "Once a photo is on this computer, its copy in the field member's Google Drive:": (
            "Quando uma foto estiver neste computador, sua cópia no Google Drive do membro de campo:"
        ),
        "One QR code for all field members (each writes their name)": (
            "Um código QR para todos os membros de campo (cada um escreve seu nome)"
        ),
        "Per-member QR mode: each field member needs their own QR code (Field member QR code…).": (
            "Modo QR por membro: cada membro de campo precisa de seu próprio código QR "
            "(Código QR do membro de campo…)."
        ),
        "Per-member overrides (personal QR codes)": (
            "Substituições por membro de campo (códigos QR pessoais)"
        ),
        "Repeating item (added in the field)": "Item repetível (adicionado em campo)",
        "Select a field member in the list first.": (
            "Selecione primeiro um membro de campo na lista."
        ),
        "Select a field member with a device ID in the list first.": (
            "Selecione primeiro um membro de campo com ID de dispositivo na lista."
        ),
        "Separate QR code per field member (verified identity & instant revoke)": (
            "Código QR separado por membro de campo (identidade verificada e revogação imediata)"
        ),
        "Set tracking mode, work hours, and per-member or per-job tracking rules.": (
            "Definir o modo de rastreamento, o horário de trabalho e as regras por membro de campo ou por trabalho."
        ),
        "Field member QR code revoked": "Código QR do membro de campo revogado",
        "Field member QR code…": "Código QR do membro de campo…",
        "Field member name:": "Nome do membro de campo:",
        "Field member: {name}": "Membro de campo: {name}",
        "Field members": "Membros de campo",
        (
            "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
            "photos still on their way can never be opened and every field member must scan a new code. "
            "The backup is one small file locked with a strong password; keep it away from this computer."
        ): (
            "As chaves deste computador não têm backup. Se o Windows for reinstalado ou o disco falhar, "
            "as fotos ainda a caminho nunca poderão ser abertas e cada membro de campo terá de escanear um código "
            "novo. O backup é um pequeno arquivo trancado com uma senha forte; guarde-o longe deste computador."
        ),
        "Through the field member's own Google Drive, synced to this computer.": (
            "Pelo próprio Google Drive do membro de campo, sincronizado com este computador."
        ),
        "Unified field member name:": "Nome unificado do membro de campo:",
        (
            "With this on, phones may send this project's photos through Google Drive.\n\n"
            "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
            "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
            "hidden.\n\n"
            "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
            "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
            "counts against the storage of, the field member's Google account. If this project's data must stay in the "
            "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
            "This is for this project only; it stays off for every other project."
        ): (
            "Com isto ativado, os telefones podem enviar as fotos deste projeto pelo Google Drive.\n\n"
            "Cada foto, com sua localização e notas, é criptografada no telefone para este computador. O Google e "
            "qualquer pessoa que possa ver a pasta do Drive não conseguem abri-la. A hora do arquivo, o tamanho e "
            "o ID do telefone não ficam ocultos.\n\n"
            "Os arquivos criptografados são mantidos na conta do Google em que o telefone faz login, nos servidores "
            "do Google, que podem ficar fora da Arábia Saudita. As fotos são armazenadas na pasta do escritório, "
            "mas cada arquivo pertence à conta do Google do membro de campo e conta no armazenamento dela. Se os "
            "dados deste projeto precisarem permanecer no Reino (regras da GEOSA), obtenha primeiro a aprovação do "
            "responsável.\n\n"
            "Isto vale apenas para este projeto; permanece desativado para todos os outros projetos."
        ),
        "goes to the bin when the field member taps “Free space”": (
            "vai para a lixeira quando o membro de campo toca em “Liberar espaço”"
        ),
        "Office or organisation name": "Nome do escritório ou organização",
        # Job consistency (2 "processo" + 2 "tarefa" -> "trabalho"; 2nd tarefa is already updated above)
        "Job data": "Dados do trabalho",
        "Per-open-job overrides": "Substituições por trabalho aberto",
        "{n} jobs found.": "{n} trabalhos encontrados.",
    },
    "tr": {
        "Field member": "Saha personeli",
        "Reference no.": "Referans no.",
        (
            "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
            "then enter its password. The replacement PC now has the same office identity and QR codes, "
            "so field members do not need to scan a new code."
        ): (
            "2. Saha Fotoğrafları → Anahtarı geri yükle… bölümünü açın, anahtar yedek dosyasını (.biruni-key) "
            "seçin ve parolasını girin. Yeni bilgisayar artık aynı ofis kimliğine ve QR kodlarına sahiptir; "
            "saha personelinin yeni bir kod taramasına gerek kalmaz."
        ),
        (
            "A web page cannot send positions while the phone is locked or the page is closed. "
            "You will see the time each field member was last seen."
        ): (
            "Bir web sayfası, telefon kilitliyken veya sayfa kapalıyken konum gönderemez. "
            "Her saha personelinin son görülme zamanını görürsünüz."
        ),
        "Any field member": "Herhangi bir saha personeli",
        "Check keys, second copy, field member queues, account owners and print the emergency sheet.": (
            "Anahtarları, ikinci kopyayı, saha personeli kuyruklarını, hesap sahiplerini kontrol edin "
            "ve acil durum sayfasını yazdırın."
        ),
        "Create or show a personal QR code with a secret key for one field member.": (
            "Bir saha personeli için gizli anahtarlı kişisel QR kodu oluşturun veya gösterin."
        ),
        "Each field member must use their own personal QR code": (
            "Her saha personeli kendi kişisel QR kodunu kullanmalıdır"
        ),
        "Invalid or replaced field member QR code": (
            "Geçersiz veya değiştirilmiş saha personeli QR kodu"
        ),
        "New QR code for this field member": "Bu saha personeli için yeni QR kodu",
        (
            "Office folder: {path}. Share it with each field member's Google account as Editor "
            "(right-click → Google Drive → Share, or from drive.google.com). "
            "The field member then chooses it once on the phone."
        ): (
            "Ofis klasörü: {path}. Her saha personelinin Google hesabıyla Düzenleyici olarak paylaşın "
            "(sağ tık → Google Drive → Paylaş veya drive.google.com üzerinden). "
            "Ardından saha personeli bunu telefondan bir kez seçer."
        ),
        "Once a photo is on this computer, its copy in the field member's Google Drive:": (
            "Bir fotoğraf bu bilgisayara ulaştığında, saha personelinin Google Drive'ındaki kopyası:"
        ),
        "One QR code for all field members (each writes their name)": (
            "Tüm saha personeli için tek QR kodu (herkes kendi adını yazar)"
        ),
        "Per-member QR mode: each field member needs their own QR code (Field member QR code…).": (
            "Saha personeli başına QR modu: her saha personelinin kendi QR koduna ihtiyacı vardır "
            "(Saha personeli QR kodu…)."
        ),
        "Per-member overrides (personal QR codes)": (
            "Saha personeli başına özel ayarlar (kişisel QR kodları)"
        ),
        "Repeating item (added in the field)": "Tekrarlanan öğe (sahada eklenir)",
        "Select a field member in the list first.": "Önce listeden bir saha personeli seçin.",
        "Select a field member with a device ID in the list first.": (
            "Önce listeden cihaz kimliği olan bir saha personeli seçin."
        ),
        "Separate QR code per field member (verified identity & instant revoke)": (
            "Her saha personeli için ayrı QR kodu (doğrulanmış kimlik ve anında iptal)"
        ),
        "Set tracking mode, work hours, and per-member or per-job tracking rules.": (
            "İzleme modunu, çalışma saatlerini ve saha personeli veya iş başına izleme kurallarını ayarlayın."
        ),
        "Field member QR code revoked": "Saha personeli QR kodu iptal edildi",
        "Field member QR code…": "Saha personeli QR kodu…",
        "Field member name:": "Saha personeli adı:",
        "Field member: {name}": "Saha personeli: {name}",
        "Field members": "Saha personeli",
        (
            "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
            "photos still on their way can never be opened and every field member must scan a new code. "
            "The backup is one small file locked with a strong password; keep it away from this computer."
        ): (
            "Bu bilgisayarın anahtarları yedeklenmedi. Windows yeniden kurulursa ya da disk bozulursa "
            "yoldaki fotoğraflar asla açılamaz ve her saha personeli yeni bir kod taramak zorunda kalır. "
            "Yedek, güçlü bir parolayla kilitlenmiş küçük bir dosyadır; onu bu bilgisayardan uzakta saklayın."
        ),
        "Through the field member's own Google Drive, synced to this computer.": (
            "Saha personelinin bu bilgisayarla eşitlenen kendi Google Drive'ı üzerinden."
        ),
        "Unified field member name:": "Birleştirilmiş saha personeli adı:",
        (
            "With this on, phones may send this project's photos through Google Drive.\n\n"
            "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
            "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
            "hidden.\n\n"
            "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
            "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
            "counts against the storage of, the field member's Google account. If this project's data must stay in the "
            "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
            "This is for this project only; it stays off for every other project."
        ): (
            "Bu seçenek açıkken, telefonlar bu projenin fotoğraflarını Google Drive üzerinden gönderebilir.\n\n"
            "Her fotoğraf, konumu ve notlarıyla birlikte, bu bilgisayar için telefonda şifrelenir. Google ve Drive "
            "klasörünü görebilen hiç kimse onu açamaz. Dosyanın zamanı, boyutu ve telefonun kimliği gizlenmez.\n\n"
            "Şifrelenmiş dosyalar, telefonun oturum açtığı Google hesabında, Suudi Arabistan dışında bulunabilecek "
            "Google sunucularında tutulur. Fotoğraflar ofisin klasöründe depolanır, ancak her dosyanın sahibi saha "
            "personelinin Google hesabıdır ve onun depolama alanından düşülür. Bu projenin verilerinin Krallık içinde "
            "kalması gerekiyorsa (GEOSA kuralları), önce sorumlu kişiden onay alın.\n\n"
            "Bu yalnızca bu proje içindir; diğer tüm projelerde kapalı kalır."
        ),
        "goes to the bin when the field member taps “Free space”": (
            "saha personeli “Yer aç” seçeneğine dokunduğunda çöp kutusuna gider"
        ),
        "Office or organisation name": "Ofis veya kurum adı",
    },
    "fa": {
        "Field member": "عضو میدانی",
        "Reference no.": "شمارهٔ مرجع",
        (
            "2. Open Field Photos → Restore key… and choose the key backup file (.biruni-key), "
            "then enter its password. The replacement PC now has the same office identity and QR codes, "
            "so field members do not need to scan a new code."
        ): (
            "۲. «عکس‌های میدانی» ← «بازیابی کلید…» را باز کنید و فایل پشتیبان کلید (.biruni-key) را انتخاب کرده "
            "و رمز عبورش را وارد کنید. رایانهٔ جایگزین اکنون همان هویت دفتر و همان کدهای QR را دارد و "
            "اعضای میدانی نیازی به اسکن کد جدید ندارند."
        ),
        (
            "A web page cannot send positions while the phone is locked or the page is closed. "
            "You will see the time each field member was last seen."
        ): (
            "یک صفحهٔ وب نمی‌تواند هنگام قفل بودن گوشی یا بسته بودن صفحه موقعیت بفرستد. "
            "زمان آخرین مشاهدهٔ هر عضو میدانی را خواهید دید."
        ),
        "Any field member": "هر عضو میدانی",
        "Check keys, second copy, field member queues, account owners and print the emergency sheet.": (
            "بررسی کلیدها، نسخهٔ دوم، صف‌های اعضای میدانی، مالکان حساب‌ها و چاپ برگهٔ اضطراری."
        ),
        "Create or show a personal QR code with a secret key for one field member.": (
            "ایجاد یا نمایش کد QR شخصی با کلید محرمانه برای یک عضو میدانی."
        ),
        "Each field member must use their own personal QR code": (
            "هر عضو میدانی باید از کد QR شخصی خود استفاده کند"
        ),
        "Invalid or replaced field member QR code": (
            "کد QR عضو میدانی نامعتبر است یا جایگزین شده است"
        ),
        "New QR code for this field member": "کد QR جدید برای این عضو میدانی",
        (
            "Office folder: {path}. Share it with each field member's Google account as Editor "
            "(right-click → Google Drive → Share, or from drive.google.com). "
            "The field member then chooses it once on the phone."
        ): (
            "پوشه دفتر: {path}. آن را با حساب Google هر عضو میدانی به عنوان ویرایشگر هم‌رسانی کنید "
            "(کلیک راست → Google Drive → هم‌رسانی، یا از drive.google.com). "
            "سپس عضو میدانی یک بار آن را در گوشی انتخاب می‌کند."
        ),
        "Once a photo is on this computer, its copy in the field member's Google Drive:": (
            "پس از اینکه عکس به این رایانه منتقل شد، نسخه آن در Google Drive عضو میدانی:"
        ),
        "One QR code for all field members (each writes their name)": (
            "یک کد QR برای همه اعضای میدانی (هر کس نام خود را می‌نویسد)"
        ),
        "Per-member QR mode: each field member needs their own QR code (Field member QR code…).": (
            "حالت کد QR برای هر عضو میدانی: هر عضو میدانی به کد QR مخصوص خود نیاز دارد (کد QR عضو میدانی…)."
        ),
        "Per-member overrides (personal QR codes)": (
            "تنظیم اختصاصی هر عضو میدانی (کدهای QR شخصی)"
        ),
        "Repeating item (added in the field)": "مورد تکرارشونده (در میدان اضافه می‌شود)",
        "Select a field member in the list first.": (
            "ابتدا یک عضو میدانی را از فهرست انتخاب کنید."
        ),
        "Select a field member with a device ID in the list first.": (
            "ابتدا یک عضو میدانی دارای شناسه دستگاه را از فهرست انتخاب کنید."
        ),
        "Separate QR code per field member (verified identity & instant revoke)": (
            "کد QR جداگانه برای هر عضو میدانی (هویت تأییدشده و لغو فوری)"
        ),
        "Set tracking mode, work hours, and per-member or per-job tracking rules.": (
            "تنظیم حالت ردیابی، ساعات کاری و قواعد ردیابی برای هر عضو میدانی یا هر مأموریت."
        ),
        "Field member QR code revoked": "کد QR عضو میدانی لغو شد",
        "Field member QR code…": "کد QR عضو میدانی…",
        "Field member name:": "نام عضو میدانی:",
        "Field member: {name}": "عضو میدانی: {name}",
        "Field members": "اعضای میدانی",
        (
            "This computer's keys are not backed up. If Windows is reinstalled or the disk fails, "
            "photos still on their way can never be opened and every field member must scan a new code. "
            "The backup is one small file locked with a strong password; keep it away from this computer."
        ): (
            "از کلیدهای این رایانه پشتیبان گرفته نشده است. اگر Windows دوباره نصب شود یا دیسک خراب شود، "
            "عکس‌هایی که هنوز در راه‌اند هرگز باز نمی‌شوند و هر عضو میدانی باید کد جدیدی اسکن کند. "
            "پشتیبان یک فایل کوچک است که با رمز عبور قوی قفل شده؛ آن را دور از این رایانه نگه دارید."
        ),
        "Through the field member's own Google Drive, synced to this computer.": (
            "از طریق Google Drive خود عضو میدانی، همگام‌سازی‌شده با این رایانه."
        ),
        "Unified field member name:": "نام یکسان‌شده عضو میدانی:",
        (
            "With this on, phones may send this project's photos through Google Drive.\n\n"
            "Each photo, with its location and notes, is encrypted on the phone for this computer. Google and "
            "anyone who can see the Drive folder cannot open it. The file's time, size and the phone's ID are not "
            "hidden.\n\n"
            "The encrypted files are kept in the Google account the phone signs in to, on Google's servers, which "
            "may be outside Saudi Arabia. Photos are stored in the office's folder, but each file is owned by, and "
            "counts against the storage of, the field member's Google account. If this project's data must stay in the "
            "Kingdom (GEOSA rules), get approval from whoever is responsible first.\n\n"
            "This is for this project only; it stays off for every other project."
        ): (
            "با روشن بودن این گزینه، گوشی‌ها می‌توانند عکس‌های این پروژه را از طریق Google Drive ارسال کنند.\n\n"
            "هر عکس همراه با موقعیت و یادداشت‌هایش، برای این رایانه روی گوشی رمزگذاری می‌شود. Google و هر کسی که "
            "پوشه Drive را می‌بیند نمی‌تواند آن را باز کند. زمان فایل، حجم و شناسه گوشی پنهان نیستند.\n\n"
            "فایل‌های رمزگذاری‌شده در حساب Google که گوشی به آن وارد شده، روی سرورهای Google نگهداری می‌شوند که "
            "ممکن است خارج از عربستان سعودی باشند. عکس‌ها در پوشه دفتر ذخیره می‌شوند، اما مالک هر فایل حساب Google "
            "عضو میدانی است و از فضای ذخیره‌سازی آن کم می‌شود. اگر داده‌های این پروژه باید در پادشاهی باقی بمانند "
            "(قوانین GEOSA)، ابتدا از فرد مسئول تأییدیه بگیرید.\n\n"
            "این تنظیم فقط برای همین پروژه است؛ برای هر پروژه دیگری خاموش می‌ماند."
        ),
        "goes to the bin when the field member taps “Free space”": (
            "وقتی عضو میدانی روی “آزادسازی فضا” ضربه بزند به سطل زباله می‌رود"
        ),
        "Office or organisation name": "نام دفتر یا سازمان",
        # Category D (Jobs -> مأموریت everywhere per coordinator decision #3)
        "Capture Job Report": "گزارش مأموریت تصویربرداری",
        "Capture job": "مأموریت تصویربرداری",
        "Capture jobs": "مأموریت‌های عکس‌برداری",
        "Close job": "بستن مأموریت",
        "Complete every required item or give a reason before finishing.": (
            "پیش از پایان مأموریت، همه بندهای الزامی را کامل کنید یا دلیل بیاورید."
        ),
        "Create and manage capture jobs and checklist templates sent to the phones.": (
            "ایجاد و مدیریت مأموریت‌های عکس‌برداری و الگوهای فهرست بررسی ارسالی به تلفن‌ها."
        ),
        (
            "Create field jobs from a capture template. Open jobs are sent to the phones with the guide; "
            "each job keeps its own frozen copy of the template."
        ): (
            "مأموریت‌های میدانی را از یک الگوی عکس‌برداری بسازید. مأموریت‌های باز همراه راهنما به تلفن‌ها "
            "فرستاده می‌شوند و هر مأموریت نسخهٔ ثابت الگوی خود را نگه می‌دارد."
        ),
        "Extra photo for this job": "عکس اضافی برای این مأموریت",
        "Finish job": "پایان مأموریت",
        "Job ID": "شناسه مأموریت",
        "Job data": "اطلاعات مأموریت",
        "Job details": "جزئیات مأموریت",
        "Job finished on this phone": "مأموریت در این تلفن پایان یافت",
        "Job number": "شمارهٔ مأموریت",
        "Job progress": "پیشرفت مأموریت",
        "Job questions": "پرسش‌های مأموریت",
        "Job questions ({n})…": "پرسش‌های مأموریت ({n})…",
        "Job title:": "عنوان مأموریت:",
        "Jobs…": "مأموریت‌ها…",
        "New job": "مأموریت جدید",
        "New job…": "مأموریت جدید…",
        "No coordinates recorded for this job": "هیچ مختصاتی برای این مأموریت ثبت نشده است",
        "No job (free photos)": "بدون مأموریت (عکس‌های آزاد)",
        "No open jobs.": "هیچ مأموریت بازی وجود ندارد.",
        "Optional — defaults to the title question or job ID": (
            "اختیاری — به طور پیش‌فرض از پرسش عنوان یا شناسهٔ مأموریت گرفته می‌شود"
        ),
        "Per-open-job overrides": "تنظیم اختصاصی هر مأموریت باز",
        "Photos without an item during this job ({n})": (
            "عکس‌های بدون بند در طول این مأموریت ({n})"
        ),
        "Reopen job": "بازگشایی مأموریت",
        "Too many open jobs to send to the phones (exceeds {kb} KB). Close finished jobs first.": (
            "تعداد مأموریت‌های باز برای ارسال به تلفن‌ها بیش از حد است (بیش از {kb} کیلوبایت). "
            "ابتدا مأموریت‌های تکمیل‌شده را ببندید."
        ),
        "Unknown job": "مأموریت ناشناخته",
        "{n} jobs found.": "{n} مأموریت یافت شد.",
        "{n} open jobs ready for the phones.": "{n} مأموریت باز آمادهٔ ارسال به تلفن‌هاست.",
    },
}

# ---------------------------------------------------------------------------
# 3. Allow-listed code files for single-line tr() replacements
# ---------------------------------------------------------------------------
ALLOW_FILES = (
    os.path.join("field_photos", "dock.py"),
    os.path.join("field_photos", "server.py"),
    os.path.join("field_photos", "capture_jobs.py"),
    os.path.join("field_photos", "capture_report.py"),
    os.path.join("field_photos", "archive_xlsx.py"),
    os.path.join("field_photos", "archive_search.py"),
    os.path.join("field_photos", "capture_progress.py"),
    os.path.join("field_photos", "tracking_dialog.py"),
    os.path.join("field_photos", "capture_dialog.py"),
    os.path.join("field_photos", "archive.py"),
    os.path.join("field_photos", "capture_templates.py"),
    os.path.join("field_photos", "form_dialog.py"),
    os.path.join("health", "checks.py"),
    os.path.join("health", "runbook.py"),
    os.path.join("health", "dialog.py"),
)

# Per-file extra single-line tr() replacements where the old key stays in i18n
# ("Surveyor" stays for algorithms/parcel_bundle.py; "Deed number" stays for capture_templates.py;
# "Engineering Office" stays for plugin.py & workbench.py).
FILE_LOCAL_TR_MAP = {
    os.path.join("field_photos", "dock.py"): {"Surveyor": "Field member"},
    os.path.join("field_photos", "capture_report.py"): {
        "Surveyor": "Field member",
        "Engineering survey office": "Office",
    },
    os.path.join("field_photos", "archive_xlsx.py"): {"Surveyor": "Field member"},
    os.path.join("field_photos", "archive_search.py"): {"Surveyor": "Field member"},
    os.path.join("field_photos", "tracking_dialog.py"): {"Surveyor": "Field member"},
    os.path.join("field_photos", "form_dialog.py"): {"Surveyor": "Field member"},
    os.path.join("health", "runbook.py"): {"Engineering Office": "Office"},
}


PLACE_RE = re.compile(r"\{[^{}]*\}")
TAG_RE = re.compile(r"</?[a-zA-Z][^<>]*>")


def extract_all_strings():
    res = subprocess.run(
        [sys.executable, EXTRACTOR, PLUGIN_DIR],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    return set(json.loads(res.stdout))


def apply_json():
    for lang in LANGS:
        path = os.path.join(I18N_DIR, f"{lang}.json")
        with open(path, encoding="utf-8") as f:
            old = json.load(f)

        new_dict = {}
        vals = VALUES[lang]
        add_after = {after: new_k for new_k, after in ADD}

        for k, v in old.items():
            if k in DROP:
                continue
            if k in RENAME:
                nk = RENAME[k]
                if nk not in vals:
                    raise KeyError(f"{lang}: missing renamed value for {nk!r}")
                new_dict[nk] = vals[nk]
            else:
                new_dict[k] = vals.get(k, v)
            if k in add_after:
                ak = add_after[k]
                if ak not in vals:
                    raise KeyError(f"{lang}: missing added value for {ak!r}")
                new_dict[ak] = vals[ak]

        # Sanity: ensure all VALUES keys were consumed and exist in new_dict
        for k, expected in vals.items():
            assert new_dict.get(k) == expected, f"{lang}: key {k!r} not updated!"

        text = json.dumps(new_dict, ensure_ascii=False, indent=1) + "\n"
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(f"Updated {lang}.json: {len(old)} -> {len(new_dict)} keys")


def apply_code_singleline():
    """Replace single-line tr('...') literals in allow-listed files.
    Multi-line string literals are reported and edited by hand.
    """
    for rel in ALLOW_FILES:
        full = os.path.join(PLUGIN_DIR, rel)
        with open(full, encoding="utf-8") as f:
            src = f.read()
        tree = ast.parse(src, filename=rel)
        mapping = dict(RENAME)
        mapping.update(FILE_LOCAL_TR_MAP.get(rel, {}))

        # Collect (start_byte_offset, end_byte_offset, replacement_bytes) using UTF-8 byte offsets
        # because Python AST col_offset / end_col_offset are UTF-8 byte indices within each line.
        raw_bytes = src.encode("utf-8")
        line_bytes = raw_bytes.splitlines(keepends=True)
        line_offsets = [0]
        for ln in line_bytes:
            line_offsets.append(line_offsets[-1] + len(ln))

        edits = []
        skipped_ml = []
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            fn = node.func
            is_tr = (isinstance(fn, ast.Name) and fn.id == "tr") or (
                isinstance(fn, ast.Attribute) and fn.attr == "tr"
            )
            if not (is_tr and node.args and isinstance(node.args[0], ast.Constant)):
                continue
            a0 = node.args[0]
            if not isinstance(a0.value, str) or a0.value not in mapping:
                continue
            if a0.lineno != a0.end_lineno:
                skipped_ml.append((a0.lineno, a0.value[:60]))
                continue
            s_off = line_offsets[a0.lineno - 1] + a0.col_offset
            e_off = line_offsets[a0.end_lineno - 1] + a0.end_col_offset
            orig_lit = raw_bytes[s_off:e_off].decode("utf-8")
            quote = orig_lit[0]
            new_val = mapping[a0.value]
            if quote == '"' and '"' not in new_val and "\n" not in new_val:
                rep = f'"{new_val}"'
            elif quote == "'" and "'" not in new_val and "\n" not in new_val:
                rep = f"'{new_val}'"
            else:
                rep = json.dumps(new_val, ensure_ascii=False)
            assert ast.literal_eval(rep) == new_val
            edits.append((s_off, e_off, rep.encode("utf-8")))

        if edits:
            edits.sort(key=lambda x: x[0], reverse=True)
            new_bytes = raw_bytes
            for s_off, e_off, rep in edits:
                new_bytes = new_bytes[:s_off] + rep + new_bytes[e_off:]
            new_src = new_bytes.decode("utf-8")
            # Verify AST parses cleanly
            ast.parse(new_src, filename=rel)
            with open(full, "w", encoding="utf-8", newline="\n") as f:
                f.write(new_src)
            print(f"Edited {rel}: {len(edits)} single-line tr() calls")
        for ln, preview in skipped_ml:
            print(f"  [manual multiline] {rel}:{ln} {preview!r}")


def verify_json(expected_unused=358):
    extracted = extract_all_strings()
    for lang in LANGS:
        path = os.path.join(I18N_DIR, f"{lang}.json")
        raw = open(path, "rb").read()
        assert not raw.startswith(b"\xef\xbb\xbf"), f"{lang}: BOM found"
        assert b"\r\n" not in raw, f"{lang}: CRLF found"
        d = json.loads(raw.decode("utf-8"))
        assert raw.decode("utf-8") == json.dumps(d, ensure_ascii=False, indent=1) + "\n", (
            f"{lang}: format mismatch"
        )
        missing = [k for k in extracted if k not in d]
        unused = [k for k in d if k not in extracted]
        assert not missing, f"{lang}: missing keys {missing[:5]}"
        assert len(unused) == expected_unused, (
            f"{lang}: unused={len(unused)} (expected {expected_unused}); sample={unused[:5]}"
        )
        for k, v in d.items():
            assert v.strip(), f"{lang}: empty value for {k!r}"
            assert sorted(PLACE_RE.findall(k)) == sorted(PLACE_RE.findall(v)), (
                f"{lang}: placeholder mismatch for {k!r}"
            )
            assert sorted(TAG_RE.findall(k)) == sorted(TAG_RE.findall(v)), (
                f"{lang}: HTML tag mismatch for {k!r}"
            )
            if lang != "ar":
                if len(k) <= 60:
                    assert k.count("\n") == v.count("\n"), (
                        f"{lang}: line-break mismatch for {k!r}"
                    )
                if "Biruni" in k:
                    assert "Biruni" in v, f"{lang}: Biruni missing in {k!r}"
            if lang == "fa":
                if "ي" not in k and "ك" not in k:
                    assert "ي" not in v and "ك" not in v, (
                        f"fa: Arabic ي/ك in {k!r} -> {v!r}"
                    )
    print(f"ALL 6 JSON FILES VERIFIED OK: {len(extracted)} extracted, {expected_unused} unused")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply-json", action="store_true")
    ap.add_argument("--apply-code", action="store_true")
    ap.add_argument("--verify", action="store_true")
    ap.add_argument("--expected-unused", type=int, default=358)
    args = ap.parse_args()
    if args.apply_json:
        apply_json()
    if args.apply_code:
        apply_code_singleline()
    if args.verify:
        verify_json(args.expected_unused)


if __name__ == "__main__":
    main()
