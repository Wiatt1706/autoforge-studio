const requested = new URLSearchParams(location.search).get('lang')
function savedLanguage() {
  try { return localStorage.getItem('runfold.language') } catch { return null }
}
const preferred = requested || savedLanguage() || navigator.language
export const isEnglish = !preferred.toLowerCase().startsWith('zh')
export const t = (zh: string, en: string) => isEnglish ? en : zh
document.documentElement.lang = t('zh-CN', 'en')

export function switchLanguage() {
  if (!window.confirm(t('切换语言会重新加载页面，未保存的对话或修改会丢失。继续吗？',
    'Changing language reloads the app. Unsaved chats and changes will be lost. Continue?'))) return
  const url = new URL(location.href)
  url.searchParams.delete('lang')
  try { localStorage.setItem('runfold.language', t('en', 'zh')) } catch { url.searchParams.set('lang', t('en', 'zh')) }
  location.replace(url.href)
}
