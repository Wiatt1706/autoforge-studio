import { useId } from 'react'
import { FoldPlanes } from '../ui/FoldGlyph'

/** Shared by the console, mobile pairing and remote desktop. */
export function DeviceArt() {
  const id = useId().replace(/:/g, '')
  const paint = (name: string) => 'url(#' + id + name + ')'
  return <svg aria-hidden="true" className="rf-device-art" viewBox="0 0 208 152" fill="none">
    <defs>
      <linearGradient id={id+'case'} x2=".64" y2="1">
        <stop stopColor="#fff"/><stop offset=".5" stopColor="#e6f0ff"/><stop offset="1" stopColor="#adcaff"/>
      </linearGradient>
      <linearGradient id={id+'blue'} x2=".85" y2="1">
        <stop stopColor="#56c9ff"/><stop offset=".51" stopColor="#185cff"/><stop offset="1" stopColor="#0a1b9e"/>
      </linearGradient>
      <linearGradient id={id+'sky'} x2="1" y2=".5">
        <stop stopColor="#72dfff"/><stop offset="1" stopColor="#2180ff" stopOpacity=".12"/>
      </linearGradient>
      <clipPath id={id+'screen'}><rect x="26" y="25" width="144" height="88" rx="5"/></clipPath>
    </defs>
    <ellipse cx="103" cy="132" rx="89" ry="7" fill="#071555" opacity=".15"/>
    <rect x="20" y="19" width="156" height="101" rx="10" fill={paint('case')} stroke="white" strokeWidth="1.5"/>
    <g clipPath={paint('screen')}>
      <path fill={paint('blue')} d="M26 25H170V113H26Z"/>
      <path fill={paint('sky')} d="M24 64L172 17 73 33Z M20 108L134 63 77 117H20Z"/>
      <path fill="#0e2099" opacity=".38" d="M139 17L40 117H24L98 27Z"/>
      <path fill="#abcfff" opacity=".17" d="M24 94L171 36 171 57Z"/>
      <g transform="translate(68 42) scale(2.15)" color="white"><FoldPlanes/></g>
    </g>
    <path d="M7 119H189V122Q186 129 176 129H20Q11 129 7 122Z" fill={paint('case')} stroke="#fff"/>
    <path fill="#9bb6ef" d="M76 119H120L115 123H81Z"/>
    <rect x="145" y="55" width="47" height="84" rx="10" stroke="white" strokeWidth="1.5" fill="#101c3b"/>
    <rect x="148" y="58" width="41" height="78" rx="8" fill={paint('case')}/>
    <rect x="161" y="61" width="15" height="3" rx="1.5" fill="#101c3b"/>
    <circle cx="168.5" cy="98" r="14" fill={paint('blue')}/>
    <path stroke="white" strokeWidth="3" strokeLinecap="round" strokeLinejoin="round" d="M162.5 98L167 102.5 175 93.5"/>
    <path d="M162 132H175" stroke="#142454" strokeWidth="2" strokeLinecap="round"/>
  </svg>
}
