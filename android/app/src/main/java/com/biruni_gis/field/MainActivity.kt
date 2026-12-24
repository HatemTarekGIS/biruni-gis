package com.biruni_gis.field

import android.Manifest
import android.annotation.SuppressLint
import android.app.Activity
import android.app.AlertDialog
import android.app.NotificationManager
import android.content.ActivityNotFoundException
import android.content.ClipData
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.net.http.SslError
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.provider.MediaStore
import android.view.ViewGroup
import android.view.WindowManager
import android.widget.Toast
import android.widget.FrameLayout
import android.window.OnBackInvokedDispatcher
import android.webkit.GeolocationPermissions
import android.webkit.PermissionRequest
import android.webkit.RenderProcessGoneDetail
import android.webkit.SslErrorHandler
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceRequest
import android.webkit.WebSettings
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.browser.auth.AuthTabIntent
import androidx.browser.customtabs.CustomTabsClient
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.webkit.WebViewCompat
import androidx.webkit.WebViewFeature
import java.io.File
import org.json.JSONObject

/**
 * The app is Biruni's phone page in a WebView locked to https://photos.biruni-gis.com/p/, plus what a browser
 * cannot do: record the shift's positions with the screen locked (ShiftService). The page and the app talk only
 * through a WebMessageListener limited to that exact origin and the main frame; the app never holds the room key.
 */
class MainActivity : Activity() {
    private lateinit var web: WebView
    private var bridge: NativeBridge? = null
    private var fileCallback: ValueCallback<Array<Uri>>? = null
    private var shotFile: File? = null
    private var lastCopy: PhotoCopy.Copy? = null       // the worker's copy of the last photo, until the page names it (copyIo only)
    private var askedStorage = false
    private val copyIo = java.util.concurrent.Executors.newSingleThreadExecutor()
    private var pendingGeo: Pair<String, GeolocationPermissions.Callback>? = null
    private var pendingCam: PermissionRequest? = null
    private var drivePending: DriveAuth.Pending? = null
    private var walkStarter: WalkStarter? = null       // the walk recorder's permission chain, while the page's request waits for it
    private var driveHeld: String? = null          // a Drive answer that came while the page was not listening
    private var driveHeldAt = 0L
    @Volatile var resumed = false                  // in front of the user (between onResume and onPause)
        private set
    // the page rests behind another app because the shift sends by itself (its timers are the whole process's: see PageRest)
    private val rest = PageRest(object : PageRest.Timers {
        override fun pauseAll() = web.pauseTimers()
        override fun resumeAll() = web.resumeTimers()
    })
    private val handler = Handler(Looper.getMainLooper())
    private var linkDialog: AlertDialog? = null    // "Open this link?" for a page that cannot ask itself
    private var shotCleanup: Runnable? = null      // deletes the camera's temp file two minutes after the page took it

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // the work service ended by itself (idle, timeout) while the app is behind: the page may rest now
        WorkService.onEnd = { if (!resumed && !ShiftService.running) web.onPause() }
        WebView.setWebContentsDebuggingEnabled(BuildConfig.DEBUG)
        val now = System.currentTimeMillis()
        Thread {
            try { FileStore.purge(applicationContext, now) } catch (e: Exception) {}   // old export copies
            FileStore.cleanPending(applicationContext, now)                              // unfinished rows of ours in Downloads
            // settings for native sending belong to a running shift only: none left behind by one that was killed
            if (!ShiftState.load(applicationContext).on) KeyVault(applicationContext).wipe()
        }.start()
        // the recents thumbnail would show photos, positions and room names
        if (Build.VERSION.SDK_INT >= 33) setRecentsScreenshotEnabled(false)
        if (Build.VERSION.SDK_INT >= 33) {
            onBackInvokedDispatcher.registerOnBackInvokedCallback(OnBackInvokedDispatcher.PRIORITY_DEFAULT) {
                if (web.canGoBack()) web.goBack() else finish()
            }
        }
        drivePending = DriveAuth.Pending.fromLine(savedInstanceState?.getString(KEY_DRIVE))
        val launch = intent?.dataString
        if (Origins.isDriveReturn(launch)) intent.data = null   // the page opens at home; the answer goes to it
        // the phone may close the app while the camera is open; its photo is still saved for the worker when it returns
        savedInstanceState?.getString(KEY_SHOT)?.let { n ->
            if (Regex("shot-\\d{1,20}\\.jpg").matches(n)) shotFile = File(File(cacheDir, "shots"), n)
        }
        makeWeb(savedInstanceState)
        if (Origins.isDriveReturn(launch)) driveReturn(launch, false)     // a launch link: not the browser's own answer
    }

    /** Builds the WebView; called again with no state when its renderer died (low memory) instead of crashing.
     *  url: where to open instead of the launch link (the page it was showing; memory only). */
    @SuppressLint("SetJavaScriptEnabled")
    private fun makeWeb(savedInstanceState: Bundle?, url: String? = null) {
        web = WebView(this)
        rest.wake()         // an Activity that was closed while its page rested left the timers of the whole process stopped
        // Android 15+ draws apps edge to edge: the page sits inside the system bars, which show the brand teal
        val frame = FrameLayout(this)
        frame.setBackgroundColor(getColor(R.color.brand))
        frame.addView(web, FrameLayout.LayoutParams(FrameLayout.LayoutParams.MATCH_PARENT,
            FrameLayout.LayoutParams.MATCH_PARENT))
        ViewCompat.setOnApplyWindowInsetsListener(frame) { v, insets ->
            val b = insets.getInsets(WindowInsetsCompat.Type.systemBars() or WindowInsetsCompat.Type.ime()
                or WindowInsetsCompat.Type.displayCutout())
            v.setPadding(b.left, b.top, b.right, b.bottom)
            WindowInsetsCompat.CONSUMED
        }
        setContentView(frame)
        web.settings.apply {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = false
            setGeolocationEnabled(true)
            mediaPlaybackRequiresUserGesture = true
            mixedContentMode = WebSettings.MIXED_CONTENT_NEVER_ALLOW
            setSupportMultipleWindows(false)
            javaScriptCanOpenWindowsAutomatically = false
        }
        // a shift's page keeps running when the app is behind another one
        web.setRendererPriorityPolicy(WebView.RENDERER_PRIORITY_IMPORTANT, false)
        web.webViewClient = Client()
        web.webChromeClient = Chrome()
        if (WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER)) {
            val b = NativeBridge(this)
            bridge = b
            WebViewCompat.addWebMessageListener(web, "BiruniNative", setOf(Origins.ORIGIN), b)
        }
        val restored = savedInstanceState != null && web.restoreState(savedInstanceState) != null
        if (!restored) web.loadUrl(url ?: Origins.startUrl(intent?.dataString))
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        val url = intent.dataString
        if (Origins.isDriveReturn(url)) {   // never loaded in the WebView: its fragment is a Google token
            driveReturn(url, false)
            return
        }
        // a link can carry another project's room, relay and computer key: it never replaces the page unasked
        when (LinkGuard.decide(url, Origins.isPage(web.url), bridge?.pageCaps)) {
            LinkGuard.Action.IGNORE -> {}
            LinkGuard.Action.LOAD -> { setIntent(intent); web.loadUrl(url!!) }
            LinkGuard.Action.FORWARD -> if (bridge?.sendLink(url!!) != true) askLink(intent, url!!)
            LinkGuard.Action.ASK -> askLink(intent, url!!)
        }
    }

    /** For a page that cannot ask itself: Stay is the default; the link loads only on Open. */
    private fun askLink(intent: Intent, url: String) {
        linkDialog?.dismiss()
        val d = AlertDialog.Builder(this)
            .setTitle(R.string.link_title)
            .setMessage(R.string.link_message)
            .setNegativeButton(R.string.link_stay, null)
            .setPositiveButton(R.string.link_open) { _, _ -> setIntent(intent); web.loadUrl(url) }
            .create()
        d.setOnDismissListener { if (linkDialog === d) linkDialog = null }
        linkDialog = d
        d.show()
        // a button under another app's overlay does not take the touch (tapjacking); Stay has the focus
        d.getButton(AlertDialog.BUTTON_POSITIVE)?.filterTouchesWhenObscured = true
        d.getButton(AlertDialog.BUTTON_NEGATIVE)?.apply { filterTouchesWhenObscured = true; requestFocus() }
    }

    /** The one-time notice that a rescued photo in Downloads/Biruni is visible to other apps (Android 10+). */
    fun toastRescue() {
        Toast.makeText(this, R.string.rescue_notice, Toast.LENGTH_LONG).show()
    }

    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        web.saveState(outState)
        drivePending?.let { outState.putString(KEY_DRIVE, it.toLine()) }
        if (fileCallback != null) shotFile?.let { outState.putString(KEY_SHOT, it.name) }
    }

    override fun onResume() {
        super.onResume()
        resumed = true
        WorkService.stop()      // in front again: the page sends by itself
        rest.wake()
        web.onResume()
        bridge?.onVisible()
        flushDrive()
    }

    // ---- Google Drive (DriveAuth) ----------------------------------------------------------------------------

    /** Opens Google's sign-in (kind link) or the Drive helper's folder picker (kind pick) in the browser.
     *  false = no browser could open it. */
    fun driveStart(kind: String, name: String, token: String, exp: Long, lang: String): Boolean {
        val state = DriveAuth.newState()
        val url = if (kind == DriveAuth.KIND_LINK) DriveAuth.authUrl(state)
        else DriveAuth.pickUrl(state, name, token, exp, lang) ?: return false
        val i = AuthTabIntent.Builder().build().intent
        i.data = Uri.parse(url)
        i.putExtra(AuthTabIntent.EXTRA_HTTPS_REDIRECT_HOST, Origins.HOST)
        i.putExtra(AuthTabIntent.EXTRA_HTTPS_REDIRECT_PATH, DriveAuth.RETURN_PATH)
        CustomTabsClient.getPackageName(this, null)?.let { i.setPackage(it) }
        drivePending = DriveAuth.Pending(state, kind, System.currentTimeMillis() + DriveAuth.TTL_MS, name)
        driveFlowAt(System.currentTimeMillis())      // a launch link may report "lost" only while a flow of ours is recent
        return try {
            @Suppress("DEPRECATION")
            startActivityForResult(i, REQ_DRIVE)
            true
        } catch (e: ActivityNotFoundException) {
            drivePending = null
            false
        }
    }

    /** When the last Drive flow began (0 = none): one number, never the token. */
    private fun driveFlowAt(set: Long? = null): Long {
        val p = getSharedPreferences("biruni-drive", Context.MODE_PRIVATE)
        if (set != null) { p.edit().putLong("flowAt", set).apply(); return set }
        return p.getLong("flowAt", 0)
    }

    /** trusted: the browser's own answer (onActivityResult). A launch or an intent's address is not: it can only
     *  complete a flow that is waiting, and says "lost" only if a flow of ours began in the last 10 minutes. */
    private fun driveReturn(url: String?, trusted: Boolean) {
        val now = System.currentTimeMillis()
        val lostOk = DriveAuth.lostAllowed(trusted, driveFlowAt(), now)
        val r = DriveAuth.accept(drivePending, url, now, lostOk) ?: return   // not ours: ignored
        val kind = drivePending?.kind
        drivePending = null
        driveFlowAt(0)
        val o = JSONObject()
        when (r) {
            is DriveAuth.Result.Token -> o.put("ev", "driveToken").put("token", r.token).put("exp", r.expMs)
            is DriveAuth.Result.Folder -> o.put("ev", "driveFolder").put("id", r.id).put("name", r.name)
            is DriveAuth.Result.Error ->
                o.put("ev", if (kind == DriveAuth.KIND_PICK) "driveFolder" else "driveToken").put("err", r.code)
        }
        sendDrive(o.toString())
    }

    private fun sendDrive(json: String) {
        if (bridge?.postDrive(json) == true) return
        driveHeld = json            // the page is loading: given to it on its hello (at most 2 minutes later)
        driveHeldAt = System.currentTimeMillis()
    }

    /** Called on resume and on the page's hello. */
    fun flushDrive() {
        val held = driveHeld ?: return
        if (System.currentTimeMillis() - driveHeldAt > 120_000L) { driveHeld = null; return }
        if (bridge?.postDrive(held) == true) driveHeld = null
    }

    override fun onPause() {
        resumed = false
        // the satellite monitor never runs behind another app (full tracking is device-wide and costs battery)
        bridge?.stopGnss("pause")
        // while the phone still has work to send, the work service keeps the page running (never alongside a shift)
        val kept = ShiftService.running || (!isFinishing &&
            WorkPolicy.start(bridge?.work ?: WorkPolicy.Work(), ShiftService.running, notificationsOn()) &&
            WorkService.start(this, bridge?.work ?: WorkPolicy.Work()))
        // the WebView is paused only when no shift runs: during a shift the page drains the queue in the background.
        // The exception: a shift that sends by itself, with the office confirming, and a page with nothing of its own
        // to send: then the page rests too (its timers stop, so it no longer polls and pings behind the screen)
        if (bridge?.nativeRest() == true) {
            web.onPause()
            rest.rest()
        } else if (!kept && !ShiftState.load(this).on) web.onPause()
        super.onPause()
    }

    /** Called every 15 s by the bridge while the app is behind: the page rests when native sending is healthy, and takes
     *  over again as soon as it is not (nothing confirmed for 10 minutes, or the page has work of its own). */
    fun recheckRest() {
        if (resumed || isFinishing) return
        val may = bridge?.nativeRest() == true
        if (may && !rest.resting && ShiftService.running) {
            web.onPause()
            rest.rest()
        } else if (!may && rest.resting) {
            rest.wake()
            if (ShiftService.running || WorkService.running) web.onResume()     // as it was before it rested
        }
    }

    override fun onDestroy() {
        linkDialog?.dismiss()
        dropShot(isFinishing || fileCallback == null)     // a camera that is still open writes its photo into that file
        copyIo.shutdown()                                 // what is queued still runs
        WorkService.onEnd = null
        WorkService.stop()
        bridge?.stopGnss("destroy")
        bridge?.close()
        rest.wake()             // while there is still a WebView to say it through: the process may outlive this Activity
        web.destroy()
        super.onDestroy()
    }

    /** Android 8-12 only: from 13 the OnBackInvokedCallback registered in onCreate handles back and gestures. */
    @SuppressLint("GestureBackNavigation")
    @Deprecated("Activity back handling")
    override fun onBackPressed() {
        if (web.canGoBack()) web.goBack() else @Suppress("DEPRECATION") super.onBackPressed()
    }

    fun webView(): WebView = web

    /** The screen stays on while the satellite monitor runs (a probe needs the phone still, upright and awake). */
    fun keepScreen(on: Boolean) {
        runOnUiThread {
            if (on) window.addFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
            else window.clearFlags(WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON)
        }
    }

    /** Hands a text (the GNSS report) to the phone's share sheet: text only, nothing else leaves the app. */
    fun shareText(title: String, text: String): Boolean {
        val send = Intent(Intent.ACTION_SEND).setType("text/plain")
            .putExtra(Intent.EXTRA_SUBJECT, title).putExtra(Intent.EXTRA_TEXT, text)
        return try {
            startActivity(Intent.createChooser(send, title.ifBlank { null }))
            true
        } catch (e: ActivityNotFoundException) {
            false
        }
    }

    /** One share sheet for the backup files the page sent (FileStore copies in the cache, read-only grant). */
    fun shareFiles(title: String, files: List<File>): Boolean {
        if (files.isEmpty()) return false
        return try {
            val uris = ArrayList(files.map { FileStore.uri(this, it) })
            val types = files.map { FileXfer.mimeOf(it.name) }.toSet()
            val send = if (uris.size == 1) Intent(Intent.ACTION_SEND).putExtra(Intent.EXTRA_STREAM, uris[0])
            else Intent(Intent.ACTION_SEND_MULTIPLE).putParcelableArrayListExtra(Intent.EXTRA_STREAM, uris)
            send.setType(types.singleOrNull() ?: "*/*")
            if (title.isNotBlank()) send.putExtra(Intent.EXTRA_SUBJECT, title)
            val clip = ClipData.newRawUri(title, uris[0])
            for (i in 1 until uris.size) clip.addItem(ClipData.Item(uris[i]))
            send.clipData = clip
            send.addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
            startActivity(Intent.createChooser(send, title.ifBlank { null }))
            true
        } catch (e: Exception) {      // no app to send to, or a file outside the shared folder
            false
        }
    }

    private inner class Client : WebViewClient() {
        override fun shouldOverrideUrlLoading(view: WebView, request: WebResourceRequest): Boolean {
            val url = request.url.toString()
            if (Origins.isDriveReturn(url)) return true      // a token address never loads or leaves the app
            if (request.isForMainFrame && Origins.isPage(url)) return false
            if (request.isForMainFrame) openOutside(request.url)
            return true
        }

        override fun onPageStarted(view: WebView, url: String?, favicon: android.graphics.Bitmap?) {
            if (view === web) bridge?.onPageStarted()     // a new page: replies wait for its hello
        }

        @SuppressLint("WebViewClientOnReceivedSslError")
        override fun onReceivedSslError(view: WebView, handler: SslErrorHandler, error: SslError) {
            handler.cancel()    // never overridden
        }

        /** The page's renderer was killed (low memory) or crashed: build a fresh page instead of closing the app.
         *  A running shift is not touched: ShiftService and its sealed queue live outside the WebView. */
        override fun onRenderProcessGone(view: WebView, detail: RenderProcessGoneDetail): Boolean {
            if (view !== web) return true
            // the page it was showing, read before it is destroyed: the launch link may be a stale one. Memory only.
            val last = view.url
            bridge?.close()
            bridge = null
            (view.parent as? ViewGroup)?.removeView(view)
            view.destroy()
            makeWeb(null, Origins.reloadUrl(last, intent?.dataString))      // a fresh page: it runs until the next check says it may rest
            // a page that is rebuilt behind another app rests, unless a shift or the work service needs it running
            if (!resumed && !ShiftService.running && !WorkService.running) web.onPause()
            return true
        }
    }

    private fun openOutside(uri: Uri) {
        if (uri.scheme != "https" && uri.scheme != "http" && uri.scheme != "mailto" && uri.scheme != "tel") return
        try {
            startActivity(Intent(Intent.ACTION_VIEW, uri).addCategory(Intent.CATEGORY_BROWSABLE))
        } catch (e: ActivityNotFoundException) {
            // nothing can open it
        }
    }

    private inner class Chrome : WebChromeClient() {
        override fun onGeolocationPermissionsShowPrompt(origin: String, callback: GeolocationPermissions.Callback) {
            if (!Origins.isOrigin(origin)) {
                callback.invoke(origin, false, false)
                return
            }
            if (has(Manifest.permission.ACCESS_FINE_LOCATION)) {
                callback.invoke(origin, true, false)
            } else {
                pendingGeo = origin to callback
                requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION,
                    Manifest.permission.ACCESS_COARSE_LOCATION), REQ_GEO)
            }
        }

        override fun onPermissionRequest(request: PermissionRequest) {
            // the camera for QR and barcode scanning, only for the page itself
            val ok = Origins.isOrigin(request.origin.toString()) &&
                request.resources.all { it == PermissionRequest.RESOURCE_VIDEO_CAPTURE }
            if (!ok) {
                request.deny()
                return
            }
            if (has(Manifest.permission.CAMERA)) {
                request.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE))
            } else {
                pendingCam = request
                requestPermissions(arrayOf(Manifest.permission.CAMERA), REQ_CAM)
            }
        }

        override fun onShowFileChooser(view: WebView, cb: ValueCallback<Array<Uri>>, params: FileChooserParams): Boolean {
            fileCallback?.onReceiveValue(null)
            fileCallback = cb
            val wantsImage = params.acceptTypes.any { it.startsWith("image") }
            if (wantsImage && params.isCaptureEnabled) {
                // Android 8-9 needs the storage permission for the copy in the gallery; asked with the camera's, once
                val ask = ArrayList<String>()
                if (!has(Manifest.permission.CAMERA)) ask.add(Manifest.permission.CAMERA)
                if (Build.VERSION.SDK_INT < 29 && !askedStorage && PhotoCopy.on(this@MainActivity) && !has(Manifest.permission.WRITE_EXTERNAL_STORAGE)) {
                    askedStorage = true
                    ask.add(Manifest.permission.WRITE_EXTERNAL_STORAGE)
                }
                if (ask.isNotEmpty()) {
                    requestPermissions(ask.toTypedArray(), REQ_SHOT_CAM)
                    return true
                }
                return takePhoto()
            }
            return try {
                @Suppress("DEPRECATION")
                startActivityForResult(params.createIntent(), REQ_PICK)
                true
            } catch (e: ActivityNotFoundException) {
                fileCallback = null
                false
            }
        }
    }

    /** Deletes the camera's temp photo (and the folder's others). now = at once; else it was handed to the page and goes
     *  with the timer. A new shot or the app closing ends the timer first. */
    private fun dropShot(now: Boolean) {
        shotCleanup?.let { handler.removeCallbacks(it) }
        shotCleanup = null
        if (!now) return
        File(cacheDir, "shots").listFiles()?.forEach { it.delete() }
        shotFile = null
    }

    /** The worker's own plain copy in Pictures/Biruni; the open file is read to its end even if its name is deleted. */
    private fun keepCopy(f: File) {
        val now = System.currentTimeMillis()
        val may = Build.VERSION.SDK_INT >= 29 || has(Manifest.permission.WRITE_EXTERNAL_STORAGE)
        val app = applicationContext
        copyIo.execute { lastCopy = PhotoCopy.save(app, f, now, may) }
    }

    /** The page names the photo it just kept: answers once the copy is finished. null = no photo was taken. */
    fun nameCopy(name: String, done: (PhotoCopy.Copy?) -> Unit) {
        val app = applicationContext
        copyIo.execute {
            val c = lastCopy
            lastCopy = null
            if (c != null && c.saved) PhotoCopy.rename(app, c, name)
            handler.post { done(c) }
        }
    }

    private fun takePhoto(): Boolean {
        dropShot(true)                              // the page keeps its own copy once it has read one
        val dir = File(cacheDir, "shots").apply { mkdirs() }
        val f = File(dir, "shot-${System.currentTimeMillis()}.jpg")
        shotFile = f
        val uri = FileProvider.getUriForFile(this, "$packageName.files", f)
        val i = Intent(MediaStore.ACTION_IMAGE_CAPTURE).putExtra(MediaStore.EXTRA_OUTPUT, uri)
            .addFlags(Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
        return try {
            @Suppress("DEPRECATION")
            startActivityForResult(i, REQ_SHOT)
            true
        } catch (e: ActivityNotFoundException) {
            fileCallback?.onReceiveValue(null)
            fileCallback = null
            false
        }
    }

    @Deprecated("Activity results")
    override fun onActivityResult(requestCode: Int, resultCode: Int, data: Intent?) {
        @Suppress("DEPRECATION")
        super.onActivityResult(requestCode, resultCode, data)
        if (requestCode == REQ_DRIVE) {
            if (resultCode != AuthTabIntent.RESULT_OK) driveFlowAt(0)     // any result ends the flow's clock
            when (resultCode) {
                AuthTabIntent.RESULT_OK -> driveReturn(data?.dataString, true)
                AuthTabIntent.RESULT_VERIFICATION_FAILED, AuthTabIntent.RESULT_VERIFICATION_TIMED_OUT ->
                    Unit    // the browser hands the address over as an App Link or through the return page instead
                else -> Unit    // cancelled, or a plain Custom Tab that returns at once: the state simply expires
            }
            return
        }
        val cb = fileCallback
        if (cb == null) {
            // the phone closed the app while the camera was open: the page's request is gone, the photo is not
            if (requestCode == REQ_SHOT && resultCode == RESULT_OK) shotFile?.takeIf { it.length() > 0 }?.let { f ->
                keepCopy(f)
                nameCopy("") { c ->
                    Toast.makeText(this, if (c?.saved == true) R.string.shot_kept else R.string.shot_lost, Toast.LENGTH_LONG).show()
                    dropShot(true)
                }
            }
            return
        }
        fileCallback = null
        when (requestCode) {
            REQ_SHOT -> {
                val f = shotFile
                val ok = resultCode == RESULT_OK && f != null && f.length() > 0
                val uri = f?.let { FileProvider.getUriForFile(this, "$packageName.files", it) }
                if (ok) keepCopy(f!!)      // first of all: the worker's own copy, whatever happens to the page
                // the camera app's write grant ends with its answer
                if (uri != null) revokeUriPermission(uri, Intent.FLAG_GRANT_WRITE_URI_PERMISSION or Intent.FLAG_GRANT_READ_URI_PERMISSION)
                cb.onReceiveValue(if (ok && uri != null) arrayOf(uri) else null)
                if (ok) {       // the page has two minutes to read it; then it goes from the cache
                    val r = Runnable { dropShot(true) }
                    shotCleanup = r
                    handler.postDelayed(r, SHOT_KEEP_MS)
                } else dropShot(true)
            }
            REQ_PICK -> cb.onReceiveValue(WebChromeClient.FileChooserParams.parseResult(resultCode, data))
            else -> cb.onReceiveValue(null)
        }
    }

    override fun onRequestPermissionsResult(requestCode: Int, permissions: Array<out String>, grantResults: IntArray) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        val granted = grantResults.isNotEmpty() && grantResults[0] == PackageManager.PERMISSION_GRANTED
        when (requestCode) {
            REQ_GEO -> pendingGeo?.let { (o, cb) -> cb.invoke(o, granted, false) }.also { pendingGeo = null }
            REQ_CAM -> pendingCam?.let { if (granted) it.grant(arrayOf(PermissionRequest.RESOURCE_VIDEO_CAPTURE)) else it.deny() }
                .also { pendingCam = null }
            REQ_SHOT_CAM -> if (has(Manifest.permission.CAMERA)) takePhoto() else { fileCallback?.onReceiveValue(null); fileCallback = null }
            REQ_NOTIFY -> bridge?.onNotifyPermission(granted)
            REQ_SHIFT_GEO -> bridge?.onShiftLocationPermission(granted)
            REQ_WORK_NOTIFY -> bridge?.onWorkNotify(granted)
            REQ_WALK -> walkStarter?.onResult()
            REQ_ACTIVITY -> bridge?.onActivityPermission(granted)
        }
    }

    fun has(p: String) = checkSelfPermission(p) == PackageManager.PERMISSION_GRANTED

    /** Notifications may be shown: the permission (Android 13+) and the app's switch in the phone's settings. */
    fun notificationsOn(): Boolean = getSystemService(NotificationManager::class.java).areNotificationsEnabled()

    /** Asked only after a real tap of Start in the page, never when it resumes by itself. */
    fun askWorkNotifications() {
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_WORK_NOTIFY)
        else bridge?.onWorkNotify(true)
    }

    fun askNotifications() {
        if (Build.VERSION.SDK_INT >= 33) requestPermissions(arrayOf(Manifest.permission.POST_NOTIFICATIONS), REQ_NOTIFY)
        else bridge?.onNotifyPermission(true)
    }

    /**
     * The bridge's `walkRec start`: asks, one after the other, for location, notifications and physical activity (the same
     * order as a shift, steps last), then starts the recorder. done gets "ok" or why it did not start. A refusal of the
     * steps permission means the recorder does not start at all.
     */
    fun walkRecStart(wake: Boolean, done: (String) -> Unit) {
        val s = WalkStarter(this, REQ_WALK) { r -> walkStarter = null; done(r) }
        walkStarter = s
        s.go(wake)
    }

    /** The share sheet for the walk recording (only the user's own tap in the page reaches it, with the app in front). */
    fun walkRecShare(title: String): Boolean = WalkRecFiles.share(this, title)

    /** The physical-activity permission (the step sensors), asked after notifications when a walk shift was requested. */
    fun askActivity() {
        if (Build.VERSION.SDK_INT >= 29) requestPermissions(arrayOf(Manifest.permission.ACTIVITY_RECOGNITION), REQ_ACTIVITY)
        else bridge?.onActivityPermission(true)
    }

    fun askLocation() {
        requestPermissions(arrayOf(Manifest.permission.ACCESS_FINE_LOCATION, Manifest.permission.ACCESS_COARSE_LOCATION),
            REQ_SHIFT_GEO)
    }

    companion object {
        const val REQ_GEO = 11
        const val REQ_CAM = 12
        const val REQ_SHOT = 13
        const val REQ_SHOT_CAM = 14
        const val REQ_PICK = 15
        const val REQ_NOTIFY = 16
        const val REQ_SHIFT_GEO = 17
        const val REQ_DRIVE = 18
        const val REQ_WORK_NOTIFY = 19
        const val REQ_WALK = 20
        const val REQ_ACTIVITY = 21
        const val KEY_DRIVE = "biruni-drive-pending"
        const val KEY_SHOT = "biruni-shot"
        const val SHOT_KEEP_MS = 120_000L
    }
}
