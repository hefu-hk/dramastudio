/** 工作台共享常量：镜头类型/运镜/情绪/BGM 风格/SFX 预设/镜头状态标签映射。
 *  这些是领域数据值（非 UI 文案），后端 shot 校验使用同一套取值。 */
export const SHOT_TYPES = ["远景", "全景", "中景", "近景", "特写", "过肩", "中近景"];
export const CAMERAS = ["固定", "推近", "拉远", "左摇", "右摇", "上摇", "下摇", "跟随", "环绕"];
export const EMOTIONS = ["", "中性", "平静", "喜悦", "愤怒", "悲伤", "惊讶", "激动"];
export const BGM_STYLES = ["悬疑", "热血", "温馨", "搞笑", "紧张", "史诗"];
export const SFX_PRESETS = ["ding", "chime", "whoosh", "heartbeat", "tick", "rain"];
export const ST_LABEL = { empty: "bd.empty", imaged: "bd.imaged", videoed: "bd.videoed" };
