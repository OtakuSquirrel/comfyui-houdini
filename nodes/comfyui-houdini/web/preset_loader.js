// ComfyUI 前端扩展:给 "Houdini: Run Script" 节点加一个预设下拉。
// 选中某个预设后,通过后端 API 取回脚本内容,填进 script 编辑框(可再编辑)。
//
// 与核心逻辑解耦:此扩展只做"填充编辑框"这一件事,不改变节点的执行行为。

import { app } from "../../scripts/app.js";

const PLACEHOLDER = "-- 选择预设 --";

async function fetchPresetList() {
    try {
        const resp = await fetch("/houdini/presets");
        if (!resp.ok) return [];
        const data = await resp.json();
        return data.presets || [];
    } catch (e) {
        console.warn("[comfyui-houdini] failed to list presets:", e);
        return [];
    }
}

async function fetchPresetContent(name) {
    const resp = await fetch(`/houdini/preset?name=${encodeURIComponent(name)}`);
    if (!resp.ok) throw new Error(`preset '${name}' not found`);
    const data = await resp.json();
    return data.content;
}

app.registerExtension({
    name: "comfyui.houdini.presets",
    async nodeCreated(node) {
        if (node.comfyClass !== "HoudiniRunScript") return;

        // 找到 script 编辑框 widget(用于回填内容)
        const scriptWidget = node.widgets?.find((w) => w.name === "script");
        if (!scriptWidget) return;

        const presets = await fetchPresetList();
        const options = [PLACEHOLDER, ...presets];

        // 加一个下拉 widget;选中即回填,然后自动复位到占位项(避免误触清空)
        const combo = node.addWidget(
            "combo",
            "preset",
            PLACEHOLDER,
            async (value) => {
                if (!value || value === PLACEHOLDER) return;
                try {
                    const content = await fetchPresetContent(value);
                    scriptWidget.value = content;
                    // 触发编辑框刷新
                    if (scriptWidget.inputEl) scriptWidget.inputEl.value = content;
                    node.setDirtyCanvas(true, true);
                } catch (e) {
                    console.error("[comfyui-houdini] load preset failed:", e);
                    alert(`加载预设失败: ${e.message}`);
                }
                // 复位到占位项:下拉只作"加载动作",不作持久选择
                combo.value = PLACEHOLDER;
            },
            { values: options }
        );

        // 关键:preset 下拉只是"加载动作",不能参与 ComfyUI 的 widgets_values 序列化,
        // 否则会多占一个数组位、让 script/server_url/... 的值整体错位。
        combo.serialize = false;
        if (combo.options) combo.options.serialize = false;

        // 注意:不要 splice 重排 widget 顺序!把一个 serialize=false 的 widget 挪到
        // 原生 widget 中间,会打乱 ComfyUI 按位置恢复 widgets_values 的对齐,导致
        // script/user/timeout 等值错位。让 combo 自然留在末尾即可(与 Exec 节点一致)。
    },
});
