from pathlib import Path
import hashlib
import io
import json
import re
import subprocess
import zipfile

if not Path("app/gecko/build.gradle.kts").is_file():
    raise SystemExit("Run this from the Mom Browser repository root.")

release = json.loads(subprocess.check_output([
    "curl", "-fsSL", "--retry", "3",
    "https://api.github.com/repos/gorhill/uBlock/releases/latest",
]))
assets = [
    asset for asset in release["assets"]
    if asset["name"].endswith(".firefox.signed.xpi")
]
if len(assets) != 1:
    raise SystemExit("Expected one signed Firefox package in the latest stable release.")

asset = assets[0]
digest = asset.get("digest") or ""
if not re.fullmatch(r"sha256:[a-f0-9]{64}", digest):
    raise SystemExit("The uBlock Origin release has no valid SHA-256 digest.")

xpi = subprocess.check_output([
    "curl", "-fsSL", "--retry", "3", asset["browser_download_url"]
])
if "sha256:" + hashlib.sha256(xpi).hexdigest() != digest:
    raise SystemExit("uBlock Origin release checksum mismatch.")
print(f'Bundling uBlock Origin {release["tag_name"]}.')

changes = {}


def path(name):
    matches = list(Path("app").rglob(name))
    if len(matches) != 1:
        raise SystemExit(f"Expected one {name}, found {len(matches)}.")
    return matches[0]


def edit(name, *pairs):
    file = path(name)
    source = changes.get(file, file.read_text(encoding="utf-8"))
    for old, new in pairs:
        source, count = re.subn(old, lambda _: new, source, flags=re.M | re.S)
        if not count:
            raise SystemExit(f"{file} does not match the original uploaded source.")
    changes[file] = source


remove = [
    path("AdblockModel.kt"),
    path("AppWebExtensionBackgroundPortDelegate.kt"),
    path("MyContentBlockingDelegate.kt"),
]

edit("Config.kt",
    (r"^        const val ADBLOCK_(?:ENABLED|LAST_UPDATE|LIST_URL).*?\n", ""),
    (r"^        const val DEFAULT_ADBLOCK_LIST_URL =.*?^        private const val ADBLOCK_ULTIMATE_MIGRATED_KEY.*?\n", ""),
    (r"^    var adBlockEnabled:.*?(?=^    var appWebExtensionVersion:)", ""))
edit("WebTabState.kt",
    (r"^[^\n]*var adblock: Boolean\? = null,\n", ""),
    (r"^    @Ignore\n    var blockedAds = 0\n", ""))
edit("WebEngine.kt",
    (r"^    fun onUpdateAdblockSetting[^\n]*", "    fun getUBlockSettingsUrl(): String? = null"))
edit("WebEngineWindowProviderCallback.kt",
    (r"^import android.net.Uri\n", ""),
    (r"^    fun isAd\(.*?^    fun isAdBlockingEnabled\(\): Boolean\n", ""),
    (r"^    fun onBlockedAd\(uri: String\)\n", ""))
edit("WebViewEx.kt",
    (r"^import android.os.(?:Handler|Looper)\n", ""),
    (r"^    private val uiHandler.*?\n", ""),
    (r"^        fun (?:isAdBlockingEnabled|isAd|onBlockedAd)\([^\n]*\n", ""),
    (r"safeBrowsingEnabled = callback.isAdBlockingEnabled\(\)", "safeBrowsingEnabled = true"),
    (r"^                if \(!callback.isAdBlockingEnabled\(\)\).*?(?=^            })",
     "                return super.shouldInterceptRequest(view, request)\n"),
    (r"^    fun onUpdateAdblockSetting\(.*?^    }\n\n", ""))
edit("WebViewWebEngine.kt",
    (r"^import (?:android.webkit.WebResourceRequest|android.net.Uri)\n", ""),
    (r"^    override fun onUpdateAdblockSetting\(.*?^    }\n\n", ""),
    (r"^        override fun (?:isAd|isAdBlockingEnabled|onBlockedAd)\(.*?^        }\n\n", ""))
edit("MainSettingsView.kt",
    (r"^import (?:androidx.fragment.app.FragmentActivity|com.phlox.tvwebbrowser.activity.main.AdblockModel|java.text.SimpleDateFormat|java.util.\*)\n", ""),
    (r"^    var adblockModel.*?\n", ""),
    (r"^        (?:initAdBlockConfigUI|saveAdBlockListUrl)\(\)\n", ""),
    (r"^    private fun initAdBlockConfigUI\(\).*?(?=^    private fun initUAStringConfigUI)", ""))
edit("MainActivity.kt",
    (r"^private lateinit var adblockModel.*?\n", ""),
    (r"^adblockModel = .*?\n", ""),
    (r"vb.ibAdBlock.setOnClickListener \{ toggleAdBlockForTab\(\) \}",
     "vb.ibAdBlock.setOnClickListener { openUBlockSettings() }"),
    (r"^val adblockEnabled = .*?^vb.tvBlockedAdCounter.visibility = View.GONE",
     "vb.ibAdBlock.isVisible = tab.webEngine.getUBlockSettingsUrl() != null"),
    (r"^private fun toggleAdBlockForTab\(\).*?(?=^private suspend fun showPopupBlockOptions)",
     """private fun openUBlockSettings() {
    val url = tabsModel.currentTab.value?.webEngine?.getUBlockSettingsUrl() ?: return
    openInNewTab(url, tabsModel.tabsStates.size, navigateImmediately = true)
}

"""),
    (r"^tab.blockedAds = 0\n", ""),
    (r"^override fun isAd\(.*?(?=^override fun isDialogsBlockingEnabled)", ""),
    (r"^override fun onBlockedAd\(.*?(?=^override fun onBlockedDialog)", ""))
edit("view_settings_main.xml",
    (r'^    <LinearLayout\n        android:id="@\+id/llAdblock".*?(?=^  <LinearLayout\n      android:id="@\+id/llThemeSettings")', ""))
edit("activity_main.xml",
    (r'android:contentDescription="@string/toggle_ads_blocking"',
     'android:contentDescription="@string/ublock_origin_settings"\n            android:visibility="gone"'),
    (r'^        <TextView\n            android:id="@\+id/tvBlockedAdCounter".*?/>\n\n', ""))

file = Path("app/src/main/res/values/strings.xml")
changes[file] = file.read_text(encoding="utf-8").replace(
    "<resources>",
    '<resources>\n    <string name="ublock_origin_settings">uBlock Origin settings</string>',
    1,
)

edit("background.js",
    (r"^let requests = new Map\(\);.*?(?=^// Capture the headers)",
     'const tvBroPort = browser.runtime.connectNative("tvbro_bg");\n\n'),
    (r'^const MEDIA_STREAM_URL =.*?(?=^browser.webRequest.onBeforeRequest.addListener\(\n    function \(details\) \{\n        if \(details.type !== "main_frame"\))', ""))
edit("GeckoWebEngine.kt",
    (r"private const val APP_WEB_EXTENSION_VERSION = 66",
     "private const val APP_WEB_EXTENSION_VERSION = 67"),
    (r"^private const val ADGUARD_DNS_URL =\n.*?\n", ""),
    (r"^\.trustedRecursiveResolverUri\(ADGUARD_DNS_URL\)\n\.trustedRecursiveResolverMode\(.*?^\)\n",
     """// Reset the forced resolver from older installs and use Android's resolver.
.trustedRecursiveResolverUri("")
.trustedRecursiveResolverMode(GeckoRuntimeSettings.TRR_MODE_OFF)
"""),
    (r"^@Volatile\nvar activeCallback: WebEngineWindowProviderCallback\? = null",
     "private var uBlockSettingsUrl: String? = null\nprivate val uBlockInitialization = CompletableDeferred<Unit>()"),
    (r"^disableSoftwareAv1\(\)\n", """disableSoftwareAv1()

val extensionController = runtime.webExtensionController
extensionController.ensureBuiltIn(
    "resource://android/assets/extensions/ublock/",
    "uBlock0@raymondhill.net"
).then { extension ->
    if (extension != null && AppContext.provideConfig().incognitoMode &&
        !extension.metaData.allowedInPrivateBrowsing
    ) {
        extensionController.setAllowedInPrivateBrowsing(extension, true)
    } else {
        GeckoResult.fromValue(extension)
    }
}.accept({ extension ->
    uBlockSettingsUrl = extension?.metaData?.optionsPageUrl
    uBlockInitialization.complete(Unit)
}, { error ->
    Log.e(TAG, "Unable to initialize uBlock Origin", error)
    uBlockInitialization.complete(Unit)
})
"""),
    (r"^extensionInitialization.await\(\)",
     "extensionInitialization.await()\nuBlockInitialization.await()"),
    (r"^val contentBlockingDelegate = MyContentBlockingDelegate\(this\)\n", ""),
    (r"^var appWebExtensionBackgroundPortDelegate:.*?\n\n", ""),
    (r"^\.useTrackingProtection\(\n.*?^\)", ".useTrackingProtection(true)"),
    (r"^session.contentBlockingDelegate = contentBlockingDelegate\n", ""),
    (r"^appWebExtensionBackgroundPortDelegate =.*?^}\n(?=^})", ""),
    (r"extensionBackgroundReady = true\n\n}", "extensionBackgroundReady = true\n}"),
    (r"^override fun reload\(\) \{\nval enabled =.*?(?=^if \(!session.isOpen)",
     "override fun reload() {\n"),
    (r"^override fun onUpdateAdblockSetting\(newState: Boolean\) \{\}",
     "override fun getUBlockSettingsUrl(): String? = uBlockSettingsUrl"),
    (r"^activeCallback = callback\n", ""),
    (r"^val detachingCallback = callback\nif \(activeCallback === detachingCallback\) \{.*?^}\n\n", ""))

edit("MainActivity.java",
    (r"^    private static final String ADGUARD_DOH.*?\n", ""),
    (r"^                    \.trustedRecursiveResolver(?:Uri|Mode)\([^\n]*\n", ""),
    (r'^        Toast.makeText\(this, "Mom Browser: AdGuard DNS-over-HTTPS configured".*?\n', ""),
    (r"^                    \.fontSizeFactor\(1.0f\)\n",
     """                    .fontSizeFactor(1.0f)
                    .trustedRecursiveResolverUri("")
                    .trustedRecursiveResolverMode(GeckoRuntimeSettings.TRR_MODE_OFF)
"""))
legacy = path("MainActivity.java")
destination = Path("app/src/geckoIncluded/java/com/mombrowser/app/MainActivity.java")
changes[destination] = changes.pop(legacy)
remove.append(legacy)

for name, pattern in (
    ("app/build.gradle.kts", r"^    implementation\(libs.ad.block\)\n"),
    ("gradle/libs.versions.toml", r"^ad-block = .*\n"),
    ("app/proguard-rules.pro", r"^-keepclassmembers class com.brave.adblock.AdBlockClient \{[^}]*}\n"),
):
    file = Path(name)
    changes[file] = re.sub(pattern, "", file.read_text(encoding="utf-8"), flags=re.M)

file = Path("app/gecko/src/main/assets/extensions/generic/manifest.json")
changes[file] = file.read_text(encoding="utf-8").replace(
    '"version": "1.0.18"', '"version": "1.0.19"', 1
)

for name in ("app/build.gradle.kts", "app/gecko/build.gradle.kts"):
    file = Path(name)
    source = changes.get(file, file.read_text(encoding="utf-8"))
    if "ignoreAssetsPattern" not in source:
        changes[file] = source.replace(
            "android {\n",
            """android {
    androidResources {
        // WebExtensions require the _locales directory, which the default filter skips.
        ignoreAssetsPattern = "!.svn:!.git:!.ds_store:!*.scc:.*:!CVS:!thumbs.db:!picasa.ini:!*~"
    }

""",
            1,
        )

for destination, content in changes.items():
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_text(content, encoding="utf-8")

for obsolete in remove:
    obsolete.unlink()

target = Path("app/gecko/src/main/assets/extensions/ublock")
with zipfile.ZipFile(io.BytesIO(xpi)) as package:
    for entry in package.namelist():
        if not entry.startswith("META-INF/"):
            package.extract(entry, target)

print("Prepared Mom Browser and bundled uBlock Origin.")
