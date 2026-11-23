import json
from .profile import BrowserDeviceProfile


def build_layer3_init_script(profile: BrowserDeviceProfile = BrowserDeviceProfile()) -> str:
    cfg = json.dumps({
        "platform": profile.platform,
        "languages": list(profile.languages),
        "hardwareConcurrency": profile.hardware_concurrency,
        "deviceMemory": profile.device_memory,
        "webglVendor": profile.webgl_vendor,
        "webglRenderer": profile.webgl_renderer,
    })

    return f"""
(() => {{
    const cfg = {cfg};

    const defineProp = (obj, prop, getter) => {{
        try {{
            Object.defineProperty(obj, prop, {{
                get: getter,
                configurable: true,
            }});
        }} catch (_) {{}}
    }};

    defineProp(Navigator.prototype, "webdriver", () => false);
    defineProp(Navigator.prototype, "platform", () => cfg.platform);
    defineProp(Navigator.prototype, "languages", () => Object.freeze([...cfg.languages]));
    defineProp(Navigator.prototype, "hardwareConcurrency", () => cfg.hardwareConcurrency);
    defineProp(Navigator.prototype, "deviceMemory", () => cfg.deviceMemory);

    defineProp(Navigator.prototype, "plugins", () => {{
        const items = [
            {{ name: "PDF Viewer", filename: "internal-pdf-viewer", description: "Portable Document Format" }},
            {{ name: "Chrome PDF Viewer", filename: "internal-pdf-viewer", description: "" }},
            {{ name: "Chromium PDF Viewer", filename: "internal-pdf-viewer", description: "" }},
        ];
        return items;
    }});

    const markerKeys = [
        "__webdriver_evaluate", "__selenium_evaluate", "__webdriver_script_fn",
        "__webdriver_script_func", "__webdriver_script_args", "__fxdriver_evaluate",
        "__driver_unwrapped", "__webdriver_unwrapped", "__driver_evaluate",
        "__selenium_unwrapped", "__fxdriver_unwrapped", "_phantom",
        "__nightmare", "callPhantom", "_selenium", "callSelenium",
    ];
    for (const key of markerKeys) {{
        try {{
            if (key in window) delete window[key];
        }} catch (_) {{}}
    }}

    for (const key of Object.getOwnPropertyNames(window)) {{
        if (key.startsWith("cdc_")) {{
            try {{
                delete window[key];
            }} catch (_) {{}}
        }}
    }}

    if (!window.chrome) {{
        Object.defineProperty(window, "chrome", {{
            value: {{ runtime: {{}} }},
            writable: true,
            enumerable: true,
            configurable: true,
        }});
    }}

    const patchWebGL = (ctxProto) => {{
        if (!ctxProto || typeof ctxProto.getParameter !== "function") return;
        const origGetParameter = ctxProto.getParameter;
        const UNMASKED_VENDOR_WEBGL = 0x9245;
        const UNMASKED_RENDERER_WEBGL = 0x9246;

        ctxProto.getParameter = function (param) {{
            if (param === UNMASKED_VENDOR_WEBGL) return cfg.webglVendor;
            if (param === UNMASKED_RENDERER_WEBGL) return cfg.webglRenderer;
            return origGetParameter.call(this, param);
        }};
    }};

    patchWebGL(window.WebGLRenderingContext && window.WebGLRenderingContext.prototype);
    patchWebGL(window.WebGL2RenderingContext && window.WebGL2RenderingContext.prototype);
}})();
"""


async def apply_layer3_async(page, profile: BrowserDeviceProfile = BrowserDeviceProfile()) -> None:
    await page.add_init_script(build_layer3_init_script(profile))


def apply_layer3_sync(page, profile: BrowserDeviceProfile = BrowserDeviceProfile()) -> None:
    page.add_init_script(build_layer3_init_script(profile))


if __name__ == "__main__":
    try:
        from playwright.sync_api import sync_playwright

        active_profile = BrowserDeviceProfile()
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                user_agent=active_profile.user_agent,
                locale=active_profile.languages[0],
                viewport={"width": active_profile.viewport_width, "height": active_profile.viewport_height},
            )
            page = context.new_page()
            apply_layer3_sync(page, active_profile)
            page.goto("about:blank")

            snapshot = page.evaluate("""() => {
                const canvas = document.createElement("canvas");
                const gl = canvas.getContext("webgl") || canvas.getContext("experimental-webgl");
                const ext = gl ? gl.getExtension("WEBGL_debug_renderer_info") : null;
                return {
                    webdriver: navigator.webdriver,
                    platform: navigator.platform,
                    languages: Array.from(navigator.languages || []),
                    hardwareConcurrency: navigator.hardwareConcurrency,
                    deviceMemory: navigator.deviceMemory,
                    pluginsCount: (navigator.plugins || []).length,
                    hasChrome: Boolean(window.chrome),
                    webglVendor: gl && ext ? gl.getParameter(ext.UNMASKED_VENDOR_WEBGL) : null,
                    webglRenderer: gl && ext ? gl.getParameter(ext.UNMASKED_RENDERER_WEBGL) : null,
                };
            }""")
            print("[L3 CHECK]", snapshot)
            browser.close()
    except ImportError:
        print("Install Playwright: pip install playwright && playwright install chromium")