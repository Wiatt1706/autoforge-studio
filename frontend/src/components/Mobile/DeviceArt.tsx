import { useId } from 'react'

/** A small, resolution-independent version of the workspace screen and pointer. */
export function DeviceArt() {
  const id=useId().replace(/:/g,'')
  const paint=(name:string)=>'url(#'+id+name+')'
  return <svg aria-hidden="true" className="rf-device-art" viewBox="0 0 208 152" fill="none">
    <defs>
      <linearGradient id={id+'case'} x2=".75" y2="1">
        <stop stopColor="#fff"/><stop offset=".48" stopColor="#e9f2ff"/><stop offset="1" stopColor="#a5bdea"/>
      </linearGradient>
      <linearGradient id={id+'blue'} x2="1" y2="1">
        <stop stopColor="#84e3ff"/><stop offset=".43" stopColor="#3c8bff"/><stop offset="1" stopColor="#4b3dd9"/>
      </linearGradient>
      <linearGradient id={id+'glow'} x2=".9" y2=".4">
        <stop stopColor="#d2f7ff"/><stop offset=".5" stopColor="#78c3ff"/><stop offset="1" stopColor="#6781ff"/>
      </linearGradient>
      <clipPath id={id+'mask'}><rect x="32" y="22" width="140" height="86" rx="7"/></clipPath>
    </defs>
    <ellipse cx="105" cy="135" rx="60" ry="6" fill="#728fdf" opacity=".16"/>
    <path fill={paint('case')} stroke="#abc4f2" d="M88 105h26l3 25H84z"/>
    <rect x="68" y="129" width="67" height="6" rx="3" fill={paint('case')} stroke="#adbef2"/>
    <rect x="25" y="15" width="154" height="101" rx="13" stroke="#a5bcef" strokeWidth="1.3" fill={paint('case')}/>
    <g clipPath={paint('mask')}>
      <rect x="32" y="22" width="140" height="86" fill={paint('blue')}/>
      <path d="M22 92C77 97 82 16 173 17L192 69 38 134Z" fill={paint('glow')}/>
      <path d="M23 109C113 110 86 49 184 33V128H23Z" fill={paint('blue')}/>
      <path d="M61 124C138 88 96 82 176 66L177 130Z" fill="#b9bdff" opacity=".55"/>
      <path d="M73 119C110 98 135 100 179 74V122Z" fill="#6749ec" opacity=".7"/>
    </g>
    <g transform="translate(135 74)">
      <path d="M1 3Q0 -2 6 0L54 21Q59 24 53 27L32 32 25 53Q22 58 19 52Z" fill="#314bd0" opacity=".54" transform="translate(2 5)"/>
      <path d="M1 3Q0 -2 6 0L54 21Q59 24 53 27L32 32 25 53Q22 58 19 52Z" fill={paint('case')} stroke="#fff" strokeWidth="3"/>
    </g>
  </svg>
}
