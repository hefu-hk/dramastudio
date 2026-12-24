/** 工作台局部导航：仅同项目、同剧集的标签切换由当前工作台处理。 */
let navigator = null;

export function registerWorkbenchNavigator(handler) {
  navigator = handler;
}

export function clearWorkbenchNavigator() {
  navigator = null;
}

export function navigateWorkbench(hash) {
  if (!navigator) return false;
  if (navigator(hash)) return true;
  navigator = null;
  return false;
}
