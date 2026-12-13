import jsQR from 'jsqr'

self.onmessage = ({data}:{data:{pixels:ImageData;photo:boolean}})=>{
  const {pixels,photo}=data
  const code=jsQR(pixels.data,pixels.width,pixels.height,{
    inversionAttempts:photo?'attemptBoth':'dontInvert',
  })
  self.postMessage(code?.data || '')
}
