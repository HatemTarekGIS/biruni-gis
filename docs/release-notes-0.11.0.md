**Biruni GIS 0.11.0**: work that comes back is now compared value by value.

### What's new
- **Both sides are kept.** A Diwan copy, a QField field copy or a branch that comes back is compared with the main file and with what was sent. A change made on one side only is kept; only a value changed on both sides is asked about.
- **One window.** You see what will change, answer the questions, apply, and can undo. "What Came Back" lists every return.
- **Team rooms.** When a newer save replaces something you wrote, it is kept in the conflicts tab, with "Join both" when the two shapes can be joined.
- **Columns marked personal** no longer go into a QField field copy.
- **Exporting a large copy** to GeoPackage takes seconds instead of minutes.

### Good to know
- **Copies that are already out keep working.** A copy made by an earlier version comes back as before, with more questions where it cannot be known which side changed a value.
- **A hidden folder named `.sent` appears beside your data** when you send a copy. It holds, for each copy, what was sent, so that the return can be compared with it. Columns marked personal or left out are not in it. Records of copies that came back are removed after 30 days; a copy that is still out is never removed unless you choose "Forget".
- **Before a returned Diwan copy is written into your file**, the file as it was is kept beside it.
- **To go back to the previous way:** Settings › Advanced › "Bringing work back: the previous way".

---

<div dir="rtl">

**Biruni GIS 0.11.0**: صار العمل العائد يُقارَن قيمةً قيمة.

### الجديد
- **يُحفَظ عمل الطرفين.** تُقارَن نسخة الديوان أو نسخة الميدان في QField أو الفرع العائد بالملف الأساسي وبما أُرسل. ما تغيّر في طرف واحد يبقى، ولا يُسأل إلا عمّا تغيّر في الطرفين.
- **نافذة واحدة.** ترى ما سيتغيّر، وتجيب عن الأسئلة، ثم تطبّق، ويمكنك التراجع. ويعرض الأمر «ما عاد من العمل» كل ما عاد.
- **غرف الفريق.** إذا حلّ حفظ أحدث محل شيء كتبته، بقي ما كتبته في تبويب التعارضات، مع «دمج الاثنين» إذا أمكن دمج الشكلين.
- **الأعمدة المعلَّمة شخصية** لم تعد تخرج مع نسخة الميدان في QField.
- **تصدير نسخة كبيرة** إلى GeoPackage يستغرق ثواني بدلاً من دقائق.

### يحسن أن تعرف
- **النسخ التي أرسلتها من قبل تبقى صالحة.** النسخة التي أنشأها إصدار أقدم تعود كما كانت، مع أسئلة أكثر حين لا يمكن معرفة الطرف الذي غيّر القيمة.
- **يظهر بجوار بياناتك مجلد مخفي اسمه `.sent`** عند إرسال نسخة. فيه ما أُرسل في كل نسخة، ليُقارَن به عند عودتها، وليست فيه الأعمدة الشخصية ولا المستبعَدة. تُحذف سجلات النسخ العائدة بعد 30 يوماً، ولا تُحذف نسخة لم تعد إلا إذا اخترت نسيانها.
- **قبل كتابة نسخة الديوان العائدة في ملفك** تُحفَظ نسخة من الملف كما كان بجواره.
- **للعودة إلى الطريقة السابقة:** الإعدادات ‹ متقدم ‹ «إعادة العمل: بالطريقة السابقة».

</div>
