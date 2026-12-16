export type VideoProfile = 'clear'|'balanced'|'economy'
type Packets = {id:string; received:number; lost:number}

// One controller per peer. Use interval loss so a bad handover doesn't
// depress quality for the rest of a long session.
export class DesktopQuality {
  profile:VideoProfile='clear'
  bytes=0
  turnBytes=0
  private lastReportedTurnBytes=0
  private previous?:Packets
  private healthy=0

  takeTurnBytesDelta():number {
    const delta=Math.max(0,Math.round(this.turnBytes-this.lastReportedTurnBytes))
    this.lastReportedTurnBytes=this.turnBytes
    return delta
  }

  measure(stats:RTCStatsReport, buffered:number, current?:VideoProfile) {
    let rtt=0, jitter=0, fps=0, loss=0, resolution=''
    let route='', selected=''
    const prevBytes=this.bytes
    stats.forEach(s=>{
      if(s.type==='transport' && s.selectedCandidatePairId)selected=s.selectedCandidatePairId
    })
    stats.forEach(s=>{
      if(s.type==='candidate-pair' && s.state==='succeeded' && (selected?s.id===selected:s.nominated)){
        rtt=Math.round((s.currentRoundTripTime || 0)*1000)
        const candidates=[s.localCandidateId,s.remoteCandidateId].map(id=>stats.get(id)?.candidateType)
        route=candidates.includes('relay')?'中继':candidates.every(Boolean)?'直连':''
      }
      if(s.type!=='inbound-rtp' || (s.kind||s.mediaType)!=='video')return
      if(Number.isFinite(s.bytesReceived))this.bytes=Math.max(this.bytes,s.bytesReceived)
      if(s.frameWidth&&s.frameHeight)resolution=s.frameWidth+'×'+s.frameHeight
      fps=Math.round(s.framesPerSecond || 0)
      jitter=Math.round((s.jitter || 0)*1000)
      const previous=this.previous
      const {id,packetsReceived:received,packetsLost:lost}=s
      if(!Number.isFinite(received)||!Number.isFinite(lost))return
      this.previous={id,received,lost}
      if(!previous || id!==previous.id || received<previous.received)return
      const dropped=Math.max(0,lost-previous.lost)
      const count=received-previous.received+dropped
      if(count>=12)loss=dropped/count
    })
    if(route==='中继'&&this.bytes>prevBytes){
      this.turnBytes+=this.bytes-prevBytes
    }
    const actual=current || this.profile
    const slowFrames=fps>0 && fps<({clear:12,balanced:9,economy:7})[actual]
    const severe=loss>=.12 || jitter>110 || buffered>4096 || rtt>=350 || (fps>0 && fps<6)
    const poor=rtt>180 || loss>=.04 || jitter>55 || buffered>1024 || slowFrames
    if(severe || poor){
      this.healthy=0
      if(severe)this.profile='economy'
      else if(this.profile==='clear')this.profile='balanced'
    }else if((fps || rtt) && rtt<130 && jitter<35 && loss<.015 && buffered<512 && actual===this.profile){
      if(++this.healthy>=4){
        this.profile=this.profile==='economy'?'balanced':'clear'
        this.healthy=0
      }
    }else this.healthy=0
    const label=actual==='economy'?'省流':actual==='balanced'?'均衡':''
    return [route,resolution,rtt?rtt+' ms':'',fps?fps+' fps':'',label].filter(Boolean).join(' · ') || '正在测速'
  }
}
