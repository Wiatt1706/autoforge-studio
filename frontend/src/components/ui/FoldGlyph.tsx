// Optical variant for 22–28 px controls. The wider notch stays open at 1×.
export function FoldPlanes() {
  return <g fill="currentColor">
    <path d="M22.35 3.2Q23.48 2.94 22.74 3.86L11.4 18.22Q10.98 18.75 10.24 18.9L1.81 20.73Q.87 20.96 1.3 20.06L3.6 15.28Q3.88 14.67 4.58 14.37L14.25 10.15 4.97 9.7Q4.18 9.67 4.63 8.93L6.01 6.83Q6.37 6.29 7.11 6.14Z"/>
    <path fill="#b3dcff" d="M14.25 10.15L10.24 18.9 1.81 20.73Q.87 20.96 1.3 20.06L3.6 15.28Q3.88 14.67 4.58 14.37Z"/>
  </g>
}

export function FoldGlyph() {
  return <svg aria-hidden="true" className="rf-fold-glyph" viewBox="0 0 24 24">
    <FoldPlanes/>
  </svg>
}
