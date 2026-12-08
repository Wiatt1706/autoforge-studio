import React from 'react'
import {
  MousePointerClick,
  Type,
  Keyboard,
  Command,
  Clock,
  ScanText,
  Image as ImageIcon,
  Globe,
  GitBranch,
  Repeat,
  Smartphone,
  Database,
  Variable,
  Code2,
  Sparkles,
  ClipboardCopy,
  ClipboardPaste,
  AppWindow,
  Crosshair,
  Camera,
  Send,
  FileText,
  Layers,
  Move,
  ArrowDownUp,
  Blocks,
} from 'lucide-react'

/** Minimalist sculpted Prism-A geometric brand mark for AutoForge Studio */
export const AutoForgeLogoMark: React.FC<{ className?: string }> = ({ className = 'w-5 h-5' }) => (
  <svg viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
    <path
      d="M11.05 4.2C11.4 3.45 12.6 3.45 12.95 4.2L19.2 19.1H16.45L12 8.2L7.55 19.1H4.8L11.05 4.2Z"
      fill="currentColor"
    />
    <path
      d="M10.1 13.6H13.85L15.15 15.15L13.35 16.75H9.55L10.8 15.15L10.1 13.6Z"
      fill="#60A5FA"
    />
  </svg>
)

/** Flagship Apple-squircle + Sapphire-Obsidian App Icon matching Desktop & Android launchers */
export const AutoForgeAppIcon: React.FC<{ className?: string }> = ({ className = 'w-9 h-9' }) => (
  <svg viewBox="0 0 64 64" fill="none" className={className} aria-hidden="true">
    <defs>
      <radialGradient id="afSqBg" cx="28%" cy="14%" r="92%">
        <stop offset="0%" stopColor="#2563EB" />
        <stop offset="46%" stopColor="#172554" />
        <stop offset="100%" stopColor="#0B1220" />
      </radialGradient>
      <linearGradient id="afPrism" x1="26" y1="36" x2="40" y2="46" gradientUnits="userSpaceOnUse">
        <stop offset="0%" stopColor="#7DD3FC" />
        <stop offset="100%" stopColor="#2563EB" />
      </linearGradient>
    </defs>
    <rect x="2" y="2" width="60" height="60" rx="15" fill="url(#afSqBg)" />
    <rect x="2.75" y="2.75" width="58.5" height="58.5" rx="14.25" stroke="white" strokeOpacity="0.16" strokeWidth="1.2" />
    <path
      d="M29.4 13.4C30.4 11.1 33.6 11.1 34.6 13.4L49.4 49.2H42.6L32 22.8L21.4 49.2H14.6L29.4 13.4Z"
      fill="#FFFFFF"
    />
    <path
      d="M27.1 36.2H36.6L40.1 40.1L35.5 44.3H25.7L28.9 40.1L27.1 36.2Z"
      fill="url(#afPrism)"
    />
  </svg>
)

/** Crisp custom geometric icon for Extract / Capture Result action */
export const ExtractResultIcon: React.FC<{ className?: string }> = ({ className = 'w-4 h-4' }) => (
  <svg viewBox="0 0 24 24" fill="none" className={className} aria-hidden="true">
    <path d="M4 8V6a2 2 0 0 1 2-2h2" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" />
    <path d="M16 4h2a2 2 0 0 1 2 2v2" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" />
    <path d="M20 16v2a2 2 0 0 1-2 2h-2" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" />
    <path d="M8 20H6a2 2 0 0 1-2-2v-2" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" />
    <path d="M12 8v7m0 0l-2.5-2.5M12 15l2.5-2.5" stroke="currentColor" strokeWidth="1.85" strokeLinecap="round" strokeLinejoin="round" />
  </svg>
)

export interface StepVisualMeta {
  icon: React.ComponentType<{ className?: string }>
  iconBg: string
  iconColor: string
  accentBorder: string
  tagLabel: string
}

export function getStepVisualMeta(type: string): StepVisualMeta {
  switch (type) {
    case 'mouse_click':
    case 'mouse_move':
      return { icon: MousePointerClick, iconBg: 'bg-[#eff6ff]', iconColor: 'text-[#1d4ed8]', accentBorder: 'border-[#bfdbfe]', tagLabel: '点击' }
    case 'mouse_drag':
      return { icon: Move, iconBg: 'bg-[#eff6ff]', iconColor: 'text-[#1d4ed8]', accentBorder: 'border-[#bfdbfe]', tagLabel: '拖拽' }
    case 'mouse_scroll':
      return { icon: ArrowDownUp, iconBg: 'bg-[#eff6ff]', iconColor: 'text-[#1d4ed8]', accentBorder: 'border-[#bfdbfe]', tagLabel: '滚轮' }
    case 'text_input':
      return { icon: Type, iconBg: 'bg-[#eef2ff]', iconColor: 'text-[#4338ca]', accentBorder: 'border-[#c7d2fe]', tagLabel: '输入' }
    case 'key_press':
      return { icon: Keyboard, iconBg: 'bg-[#f4f4f5]', iconColor: 'text-[#3f3f46]', accentBorder: 'border-[#e4e4e7]', tagLabel: '按键' }
    case 'hotkey':
      return { icon: Command, iconBg: 'bg-[#f4f4f5]', iconColor: 'text-[#3f3f46]', accentBorder: 'border-[#e4e4e7]', tagLabel: '快捷键' }
    case 'clipboard_get':
      return { icon: ClipboardCopy, iconBg: 'bg-[#ecfeff]', iconColor: 'text-[#0e7490]', accentBorder: 'border-[#a5f3fc]', tagLabel: '读取剪贴板' }
    case 'clipboard_set':
      return { icon: ClipboardPaste, iconBg: 'bg-[#ecfeff]', iconColor: 'text-[#0e7490]', accentBorder: 'border-[#a5f3fc]', tagLabel: '写入剪贴板' }
    case 'wait':
      return { icon: Clock, iconBg: 'bg-[#fafafa]', iconColor: 'text-[#52525b]', accentBorder: 'border-[#e4e4e7]', tagLabel: '等待' }
    case 'window_activate':
    case 'window_wait':
    case 'app_launch':
      return { icon: AppWindow, iconBg: 'bg-[#f4f4f5]', iconColor: 'text-[#3f3f46]', accentBorder: 'border-[#e4e4e7]', tagLabel: '窗口' }
    case 'uia_click':
    case 'uia_set_text':
    case 'uia_get_text':
      return { icon: Crosshair, iconBg: 'bg-[#ecfeff]', iconColor: 'text-[#0e7490]', accentBorder: 'border-[#a5f3fc]', tagLabel: '控件' }
    case 'image_click':
    case 'image_wait':
      return { icon: ImageIcon, iconBg: 'bg-[#fffbeb]', iconColor: 'text-[#b45309]', accentBorder: 'border-[#fde68a]', tagLabel: '找图' }
    case 'ocr_click':
    case 'ocr_read':
      return { icon: ScanText, iconBg: 'bg-[#ecfeff]', iconColor: 'text-[#0e7490]', accentBorder: 'border-[#a5f3fc]', tagLabel: type === 'ocr_read' ? '识字取数' : '找字点' }
    case 'screenshot':
      return { icon: Camera, iconBg: 'bg-[#fffbeb]', iconColor: 'text-[#b45309]', accentBorder: 'border-[#fde68a]', tagLabel: '截图' }
    case 'web_connect':
    case 'web_goto':
    case 'web_click':
    case 'web_input':
    case 'web_wait':
    case 'web_select':
    case 'web_scroll':
    case 'web_switch_tab':
    case 'web_eval_js':
      return { icon: Globe, iconBg: 'bg-[#eff6ff]', iconColor: 'text-[#1d4ed8]', accentBorder: 'border-[#bfdbfe]', tagLabel: '网页' }
    case 'web_extract':
      return { icon: ExtractResultIcon, iconBg: 'bg-[#ecfeff]', iconColor: 'text-[#0e7490]', accentBorder: 'border-[#a5f3fc]', tagLabel: '网页取数' }
    case 'condition_if':
      return { icon: GitBranch, iconBg: 'bg-[#fffbeb]', iconColor: 'text-[#b45309]', accentBorder: 'border-[#fde68a]', tagLabel: '条件分支' }
    case 'loop_list':
      return { icon: Repeat, iconBg: 'bg-[#f0fdf4]', iconColor: 'text-[#15803d]', accentBorder: 'border-[#bbf7d0]', tagLabel: '遍历卡片' }
    case 'loop':
      return { icon: Repeat, iconBg: 'bg-[#f5f3ff]', iconColor: 'text-[#6d28d9]', accentBorder: 'border-[#ddd6fe]', tagLabel: '循环' }
    case 'loop_control':
      return { icon: GitBranch, iconBg: 'bg-[#fffbeb]', iconColor: 'text-[#b45309]', accentBorder: 'border-[#fde68a]', tagLabel: '跳过/跳出' }
    case 'human_approval':
      return { icon: Smartphone, iconBg: 'bg-[#fdf4ff]', iconColor: 'text-[#a21caf]', accentBorder: 'border-[#f5d0fe]', tagLabel: '手机协助' }
    case 'pool_pop':
    case 'pool_push':
      return { icon: Database, iconBg: 'bg-[#f0fdf4]', iconColor: 'text-[#15803d]', accentBorder: 'border-[#bbf7d0]', tagLabel: type === 'pool_pop' ? '数据池取数' : '写入数据池' }
    case 'set_var':
      return { icon: Variable, iconBg: 'bg-[#f0fdf4]', iconColor: 'text-[#15803d]', accentBorder: 'border-[#bbf7d0]', tagLabel: '变量' }
    case 'python_script':
      return { icon: Code2, iconBg: 'bg-[#f5f3ff]', iconColor: 'text-[#6d28d9]', accentBorder: 'border-[#ddd6fe]', tagLabel: '脚本' }
    case 'ai_ask':
    case 'ai_vision':
      return { icon: Sparkles, iconBg: 'bg-[#f5f3ff]', iconColor: 'text-[#6d28d9]', accentBorder: 'border-[#ddd6fe]', tagLabel: 'AI' }
    case 'http_request':
      return { icon: Send, iconBg: 'bg-[#f0fdf4]', iconColor: 'text-[#15803d]', accentBorder: 'border-[#bbf7d0]', tagLabel: '接口' }
    case 'call_workflow':
      return { icon: Blocks, iconBg: 'bg-[#eef2ff]', iconColor: 'text-[#4338ca]', accentBorder: 'border-[#c7d2fe]', tagLabel: '子流程' }
    case 'log_message':
      return { icon: FileText, iconBg: 'bg-[#fafafa]', iconColor: 'text-[#52525b]', accentBorder: 'border-[#e4e4e7]', tagLabel: '日志' }
    default:
      return { icon: Layers, iconBg: 'bg-[#f4f4f5]', iconColor: 'text-[#52525b]', accentBorder: 'border-[#e4e4e7]', tagLabel: '步骤' }
  }
}
