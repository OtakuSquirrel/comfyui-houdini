// ComfyUI 前端扩展:给 "Houdini: Exec Command" 节点做**动态参数面板**。
//
// 机制:
//   - 节点后端只有两个持久字段:command(下拉) 和 kwargs_json(隐藏的 JSON 文本)。
//   - 选中某个 command 后,前端 fetch 它的头文件(HEADER),按参数类型动态创建
//     widget(float/int→数字框、enum→下拉、bool→开关、string→文本框)。
//   - 任一参数变化都会把所有参数序列化写回 kwargs_json —— 这是**唯一持久化真相源**,
//     保证 workflow 存档/重载后参数不丢。动态 widget 自身不参与序列化。
//
// 与核心逻辑解耦:前端只负责"生成面板 + 维护 kwargs_json",执行仍由后端把
// command+kwargs 组装成脚本走 MODE_SCRIPT。

import { app } from "../../scripts/app.js";

const PLACEHOLDER_CMD = "<no commands>";

async function fetchCommandList() {
    try {
        const resp = await fetch("/houdini/commands");
        if (!resp.ok) return [];
        const data = await resp.json();
        return data.commands || [];
    } catch (e) {
        console.warn("[comfyui-houdini] failed to list commands:", e);
        return [];
    }
}

async function fetchCommand(name) {
    const resp = await fetch(`/houdini/command?name=${encodeURIComponent(name)}`);
    if (!resp.ok) throw new Error(`command '${name}' not found`);
    return await resp.json();   // { name, header, source }
}

async function fetchHeader(name) {
    return (await fetchCommand(name)).header;
}

// 在页面内弹一个浮层展示口令的 raw 源码(HEADER + 函数体),供查看/复制/调试。
// 用页内 overlay 而非 window.open:后者在 await 之后调用会丢失用户手势,被弹窗
// 拦截器拦成空白页。
function showSource(name, source) {
    // 已有浮层先移除,避免叠加
    document.getElementById("hou-src-overlay")?.remove();

    const overlay = document.createElement("div");
    overlay.id = "hou-src-overlay";
    overlay.style.cssText = "position:fixed;inset:0;z-index:10000;background:rgba(0,0,0,.6);"
        + "display:flex;align-items:center;justify-content:center;";
    // 点击遮罩空白处关闭
    overlay.addEventListener("click", (e) => { if (e.target === overlay) overlay.remove(); });
    // Esc 关闭
    const onKey = (e) => { if (e.key === "Escape") { overlay.remove(); document.removeEventListener("keydown", onKey); } };
    document.addEventListener("keydown", onKey);

    const panel = document.createElement("div");
    panel.style.cssText = "width:min(820px,90vw);max-height:82vh;display:flex;flex-direction:column;"
        + "background:#1e1e1e;border:1px solid #444;border-radius:8px;overflow:hidden;"
        + "box-shadow:0 8px 40px rgba(0,0,0,.5);";

    const bar = document.createElement("div");
    bar.style.cssText = "display:flex;align-items:center;justify-content:space-between;"
        + "padding:8px 12px;background:#2a2a2a;color:#ddd;font:13px/1.4 sans-serif;";
    const title = document.createElement("span");
    title.textContent = `command: ${name}`;
    const close = document.createElement("button");
    close.textContent = "✕";
    close.style.cssText = "background:none;border:none;color:#ddd;font-size:16px;cursor:pointer;";
    close.addEventListener("click", () => overlay.remove());
    bar.append(title, close);

    const pre = document.createElement("pre");
    pre.textContent = source;                 // textContent 天然转义,安全
    pre.style.cssText = "margin:0;padding:16px;overflow:auto;white-space:pre;"
        + "font:13px/1.5 Consolas,Menlo,monospace;background:#1e1e1e;color:#ddd;";

    panel.append(bar, pre);
    overlay.appendChild(panel);
    document.body.appendChild(overlay);
}

app.registerExtension({
    name: "comfyui.houdini.command",
    async nodeCreated(node) {
        if (node.comfyClass !== "HoudiniExec") return;

        const commandWidget = node.widgets?.find((w) => w.name === "command");
        const kwargsWidget = node.widgets?.find((w) => w.name === "kwargs_json");
        if (!commandWidget || !kwargsWidget) return;

        // 隐藏 kwargs_json:它只作持久化载体,不给用户直接编辑。
        // kwargs_json 是单行 STRING(非 multiline),没有 DOM 元素,置 hidden + 零高度即可。
        // 注意:必须保持 serialize 为真(默认),它才是重载时恢复参数的持久化来源。
        kwargsWidget.type = "hidden";
        kwargsWidget.computeSize = () => [0, -4];

        // 「查看源码」按钮:在新标签页展示当前 command 的 raw 全文(HEADER + 函数体)。
        // serialize=false,不进 widgets_values(与动态参数 widget 同理)。
        const viewBtn = node.addWidget("button", "查看源码 (raw)", null, async () => {
            const name = commandWidget.value;
            if (!name || name === PLACEHOLDER_CMD) return;
            try {
                const data = await fetchCommand(name);
                showSource(data.name, data.source);
            } catch (e) {
                console.error("[comfyui-houdini] fetch command source failed:", e);
                alert(`获取源码失败: ${e.message}`);
            }
        });
        viewBtn.serialize = false;
        if (viewBtn.options) viewBtn.options.serialize = false;

        // 记录动态创建的 widget,便于切换 command 时整体清除
        node._houParamWidgets = node._houParamWidgets || [];

        // 把当前所有动态 widget 的值序列化写回 kwargs_json
        function syncKwargs() {
            const obj = {};
            for (const w of node._houParamWidgets) obj[w.name] = w.value;
            kwargsWidget.value = JSON.stringify(obj);
        }

        // 移除全部动态 widget
        function clearParamWidgets() {
            for (const w of node._houParamWidgets) {
                const i = node.widgets.indexOf(w);
                if (i >= 0) node.widgets.splice(i, 1);
            }
            node._houParamWidgets = [];
        }

        // 按 HEADER 重建面板;initial 为从 kwargs_json 恢复的已有值(可空)
        function buildPanel(header, initial) {
            clearParamWidgets();
            const params = (header && header.params) || {};
            for (const [name, spec] of Object.entries(params)) {
                const cur = (initial && name in initial) ? initial[name] : spec.default;
                let w;
                if (spec.type === "enum") {
                    w = node.addWidget("combo", name, cur ?? spec.options[0], syncKwargs,
                        { values: spec.options });
                } else if (spec.type === "bool") {
                    w = node.addWidget("toggle", name, !!cur, syncKwargs);
                } else if (spec.type === "int" || spec.type === "float") {
                    const opts = {};
                    if ("min" in spec) opts.min = spec.min;
                    if ("max" in spec) opts.max = spec.max;
                    if (spec.type === "int") { opts.step = 10; opts.precision = 0; }
                    w = node.addWidget("number", name, Number(cur ?? 0), syncKwargs, opts);
                } else { // string(含未知类型兜底)
                    w = node.addWidget("text", name, String(cur ?? ""), syncKwargs);
                }
                // 动态 widget 不参与 ComfyUI 序列化(持久化交给 kwargs_json)
                w.serialize = false;
                if (w.options) w.options.serialize = false;
                node._houParamWidgets.push(w);
            }
            syncKwargs();
            node.setDirtyCanvas(true, true);
        }

        // 切换 command:拉头文件,重建面板(切换即视为换功能,用默认值)
        async function onCommandChange(name) {
            if (!name || name === PLACEHOLDER_CMD) { clearParamWidgets(); return; }
            try {
                const header = await fetchHeader(name);
                buildPanel(header, null);
            } catch (e) {
                console.error("[comfyui-houdini] load command header failed:", e);
            }
        }

        // 用户在下拉里换 command 时触发
        const origCb = commandWidget.callback;
        commandWidget.callback = function (value) {
            origCb?.apply(this, arguments);
            onCommandChange(value);
        };

        // 从 kwargs_json 恢复已有参数并建面板(用于 workflow 重载)
        async function restoreFromKwargs() {
            const name = commandWidget.value;
            if (!name || name === PLACEHOLDER_CMD) return;
            let initial = null;
            try { initial = JSON.parse(kwargsWidget.value || "{}"); } catch (e) { initial = null; }
            try {
                const header = await fetchHeader(name);
                buildPanel(header, initial);
            } catch (e) {
                console.error("[comfyui-houdini] restore command panel failed:", e);
            }
        }

        // 重载路径:onConfigure 在恢复完 widget 值后触发,此时 kwargs_json 已有值
        const origConfigure = node.onConfigure;
        node.onConfigure = function () {
            origConfigure?.apply(this, arguments);
            restoreFromKwargs();
        };

        // 新建路径:延迟一拍(等 widget 就绪),按当前 command 建默认面板
        setTimeout(() => {
            // 若 onConfigure 已经建过(重载),就不重复建
            if (node._houParamWidgets.length === 0) onCommandChange(commandWidget.value);
        }, 0);
    },
});
