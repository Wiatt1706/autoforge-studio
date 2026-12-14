// Runfold High-Concurrency Cloud Relay Hub (Go)
// Protocol-compatible with cloud-relay/server.py v2.2.0:
//   - Zero-Base64 dedicated binary WS stream proxy (/d/{id}/api/remote/stream <-> /ws/stream/{id}/{sid})
//   - Free STUN broadcast for zero-cost WebRTC P2P (75%-85% direct rate)
//   - Per-device monthly relay byte metering with free-tier soft floor (never disconnects free users)
//   - Closed-source safe dependencies (stdlib + gorilla/websocket BSD-2-Clause)
package main

import (
	"crypto/hmac"
	"crypto/rand"
	"crypto/sha1"
	"crypto/sha256"
	"crypto/subtle"
	_ "embed"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"io"
	"log"
	"math"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"time"

	"github.com/gorilla/websocket"
)

//go:embed admin.html
var adminHTML []byte

var (
	relaySecret   = strings.TrimSpace(os.Getenv("AUTOFORGE_RELAY_SECRET"))
	proxyTimeout  = envDurationSec("AUTOFORGE_PROXY_TIMEOUT", 35)
	streamTimeout = envDurationSec("RUNFOLD_STREAM_TIMEOUT", 8)
	maxStreams    = envInt("RUNFOLD_MAX_STREAMS_PER_DEVICE", 2)

	upgrader = websocket.Upgrader{
		ReadBufferSize:  64 * 1024,
		WriteBufferSize: 64 * 1024,
		CheckOrigin:     func(*http.Request) bool { return true },
	}
)

func envInt(key string, def int) int {
	if v, err := strconv.Atoi(strings.TrimSpace(os.Getenv(key))); err == nil && v > 0 {
		return v
	}
	return def
}

func envFloat(key string, def float64) float64 {
	if v, err := strconv.ParseFloat(strings.TrimSpace(os.Getenv(key)), 64); err == nil && v >= 0 {
		return v
	}
	return def
}

func envDurationSec(key string, def float64) time.Duration {
	v := envFloat(key, def)
	if v <= 0 {
		v = def
	}
	return time.Duration(v * float64(time.Second))
}

func currentMonth() string {
	return time.Now().UTC().Format("2006-01")
}

func freeQuotaBytes() int64 {
	mb := envFloat("RUNFOLD_RELAY_FREE_QUOTA_MB", 0)
	if mb <= 0 {
		return 0
	}
	return int64(mb * 1024 * 1024)
}

func floorBytesPerSec() float64 {
	kbps := envFloat("RUNFOLD_RELAY_FLOOR_KBPS", 360)
	if kbps < 128 {
		kbps = 128
	}
	return kbps * 1000.0 / 8.0
}

func isUnlimitedDevice(deviceID string) bool {
	raw := os.Getenv("RUNFOLD_UNLIMITED_DEVICES")
	if raw == "" {
		return false
	}
	for _, item := range strings.Split(raw, ",") {
		if strings.TrimSpace(item) == deviceID {
			return true
		}
	}
	return false
}

func stunURLs() []string {
	raw := strings.TrimSpace(os.Getenv("RUNFOLD_STUN_URLS"))
	if raw == "" {
		raw = strings.TrimSpace(os.Getenv("RUNFOLD_STUN_URL"))
	}
	var out []string
	for _, item := range strings.Split(raw, ",") {
		u := strings.TrimSpace(item)
		if strings.HasPrefix(u, "stun:") {
			out = append(out, u)
			if len(out) >= 8 {
				break
			}
		}
	}
	return out
}

func randomHex(n int) string {
	b := make([]byte, n)
	_, _ = rand.Read(b)
	return hex.EncodeToString(b)
}

// safeWS serializes concurrent WebSocket writes required by gorilla/websocket.
type safeWS struct {
	conn *websocket.Conn
	mu   sync.Mutex
}

func (s *safeWS) WriteMessage(mt int, data []byte) error {
	s.mu.Lock()
	defer s.mu.Unlock()
	_ = s.conn.SetWriteDeadline(time.Now().Add(10 * time.Second))
	return s.conn.WriteMessage(mt, data)
}

func (s *safeWS) WriteJSON(v any) error {
	b, err := json.Marshal(v)
	if err != nil {
		return err
	}
	return s.WriteMessage(websocket.TextMessage, b)
}

func (s *safeWS) CloseCode(code int, reason string) {
	s.mu.Lock()
	_ = s.conn.WriteControl(websocket.CloseMessage, websocket.FormatCloseMessage(code, reason), time.Now().Add(2*time.Second))
	s.mu.Unlock()
	_ = s.conn.Close()
}

type DeviceUsage struct {
	mu             sync.Mutex
	month          string
	relayBytesIn   int64
	relayBytesOut  int64
	streamSessions int64
}

func (u *DeviceUsage) resetLocked() {
	now := currentMonth()
	if u.month != now {
		u.month = now
		u.relayBytesIn = 0
		u.relayBytesOut = 0
		u.streamSessions = 0
	}
}

func (u *DeviceUsage) record(inBytes, outBytes int64) {
	u.mu.Lock()
	u.resetLocked()
	u.relayBytesIn += inBytes
	u.relayBytesOut += outBytes
	u.mu.Unlock()
}

func (u *DeviceUsage) incSession() {
	u.mu.Lock()
	u.resetLocked()
	u.streamSessions++
	u.mu.Unlock()
}

func (u *DeviceUsage) snapshot() (month string, inB, outB, sess int64) {
	u.mu.Lock()
	u.resetLocked()
	month, inB, outB, sess = u.month, u.relayBytesIn, u.relayBytesOut, u.streamSessions
	u.mu.Unlock()
	return
}

type QuotaStatus struct {
	Tier       string `json:"tier"`
	Month      string `json:"month"`
	UsedBytes  int64  `json:"used_bytes"`
	LimitBytes int64  `json:"limit_bytes"`
	Floor      bool   `json:"floor"`
	FloorKbps  int    `json:"floor_kbps"`
}

type LicenseRecord struct {
	Code        string   `json:"code"`
	Tier        string   `json:"tier"`
	Days        int      `json:"days"`
	MaxDevices  int      `json:"max_devices"`
	CreatedAt   int64    `json:"created_at"`
	ActivatedAt int64    `json:"activated_at"`
	ExpiresAt   int64    `json:"expires_at"`
	Revoked     bool     `json:"revoked"`
	Note        string   `json:"note"`
	Devices     []string `json:"devices"`
}

type DeviceLicenseView struct {
	Tier         string `json:"tier"`
	Active       bool   `json:"active"`
	ExpiresAt    int64  `json:"expires_at"`
	DaysLeft     int    `json:"days_left"`
	MaxDevices   int    `json:"max_devices"`
	BoundDevices int    `json:"bound_devices"`
	CodeMasked   string `json:"code_masked"`
}

const codeAlphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

func makeLicenseCode(tier string) string {
	prefix := "PRO"
	if tier == "ultra" {
		prefix = "ULTRA"
	}
	seg := func() string {
		b := make([]byte, 4)
		_, _ = rand.Read(b)
		out := make([]byte, 4)
		for i := range out {
			out[i] = codeAlphabet[int(b[i])%len(codeAlphabet)]
		}
		return string(out)
	}
	return "RF-" + prefix + "-" + seg() + "-" + seg() + "-" + seg()
}

func maskLicenseCode(code string) string {
	parts := strings.Split(code, "-")
	if len(parts) >= 4 {
		return parts[0] + "-" + parts[1] + "-****-" + parts[len(parts)-1]
	}
	if len(code) > 8 {
		return code[:4] + "****" + code[len(code)-4:]
	}
	return "****"
}

func adminSecret() string {
	if s := strings.TrimSpace(os.Getenv("RUNFOLD_ADMIN_SECRET")); s != "" {
		return s
	}
	return relaySecret
}

func checkAdmin(r *http.Request) bool {
	s := adminSecret()
	if s == "" {
		return true
	}
	supplied := strings.TrimSpace(r.Header.Get("X-Runfold-Admin-Key"))
	return subtle.ConstantTimeCompare([]byte(supplied), []byte(s)) == 1
}

func tierQuotaBytes(tier string) int64 {
	switch tier {
	case "ultra":
		mb := envFloat("RUNFOLD_RELAY_ULTRA_QUOTA_MB", 81920)
		return int64(mb * 1024 * 1024)
	case "pro":
		mb := envFloat("RUNFOLD_RELAY_PRO_QUOTA_MB", 20480)
		return int64(mb * 1024 * 1024)
	default:
		return freeQuotaBytes()
	}
}

type MobileFeed struct {
	ws   *safeWS
	mu   sync.Mutex
	q    []string
	wake chan struct{}
	done chan struct{}
	once sync.Once
}

func newMobileFeed(ws *safeWS) *MobileFeed {
	return &MobileFeed{
		ws:   ws,
		wake: make(chan struct{}, 1),
		done: make(chan struct{}),
	}
}

func (m *MobileFeed) enqueue(frame, kind string) {
	m.mu.Lock()
	if kind == "run_log" && (len(m.q) >= 24 || len(frame) > 8192) {
		m.mu.Unlock()
		return
	}
	if len(m.q) >= 32 || len(frame) > 65536 {
		m.q = []string{`{"type":"sync_required"}`}
		if len(frame) <= 65536 {
			m.q = append(m.q, frame)
		}
	} else {
		m.q = append(m.q, frame)
	}
	m.mu.Unlock()
	select {
	case m.wake <- struct{}{}:
	default:
	}
}

func (m *MobileFeed) close() {
	m.once.Do(func() {
		close(m.done)
		m.ws.CloseCode(1012, "closing")
	})
}

func (m *MobileFeed) serve() {
	defer m.close()
	go func() {
		defer m.close()
		for {
			_, data, err := m.ws.conn.ReadMessage()
			if err != nil {
				return
			}
			if string(data) == "ping" {
				m.enqueue(`{"type":"pong"}`, "pong")
			}
		}
	}()
	for {
		select {
		case <-m.done:
			return
		case <-m.wake:
			for {
				m.mu.Lock()
				if len(m.q) == 0 {
					m.mu.Unlock()
					break
				}
				frame := m.q[0]
				m.q = m.q[1:]
				m.mu.Unlock()
				if err := m.ws.WriteMessage(websocket.TextMessage, []byte(frame)); err != nil {
					return
				}
			}
		}
	}
}

type PendingStream struct {
	ready chan *safeWS
	done  chan struct{}
	once  sync.Once
}

func (p *PendingStream) finish() {
	p.once.Do(func() { close(p.done) })
}

type HTTPResMsg struct {
	Status  int               `json:"status"`
	Headers map[string]string `json:"headers"`
	BodyB64 string            `json:"body_b64"`
}

type ConnectedDevice struct {
	deviceID      string
	deviceName    string
	ws            *safeWS
	connectedAt   time.Time
	mu            sync.Mutex
	pending       map[string]chan HTTPResMsg
	mobiles       map[*MobileFeed]struct{}
	pendingStream map[string]*PendingStream
	activeStreams atomic.Int32
}

type Hub struct {
	mu          sync.RWMutex
	devices     map[string]*ConnectedDevice
	usage       map[string]*DeviceUsage
	licenses    map[string]*LicenseRecord
	licenseFile string
}

func newHub() *Hub {
	h := &Hub{
		devices:     make(map[string]*ConnectedDevice),
		usage:       make(map[string]*DeviceUsage),
		licenses:    make(map[string]*LicenseRecord),
		licenseFile: strings.TrimSpace(os.Getenv("RUNFOLD_LICENSE_FILE")),
	}
	h.loadLicenses()
	return h
}

func (h *Hub) loadLicenses() {
	if h.licenseFile == "" {
		return
	}
	raw, err := os.ReadFile(h.licenseFile)
	if err != nil {
		return
	}
	var loaded map[string]*LicenseRecord
	if err := json.Unmarshal(raw, &loaded); err == nil && loaded != nil {
		h.licenses = loaded
	}
}

func (h *Hub) saveLicensesLocked() {
	if h.licenseFile == "" {
		return
	}
	_ = os.MkdirAll(filepath.Dir(h.licenseFile), 0o755)
	b, err := json.MarshalIndent(h.licenses, "", "  ")
	if err != nil {
		return
	}
	tmp := h.licenseFile + ".tmp"
	if err := os.WriteFile(tmp, b, 0o600); err == nil {
		_ = os.Rename(tmp, h.licenseFile)
	}
}

func (h *Hub) deviceLicense(deviceID string) DeviceLicenseView {
	now := time.Now().Unix()
	rank := map[string]int{"free": 0, "pro": 1, "ultra": 2}
	var best *DeviceLicenseView
	h.mu.RLock()
	for _, rec := range h.licenses {
		if rec.Revoked || rec.ExpiresAt <= now {
			continue
		}
		found := false
		for _, d := range rec.Devices {
			if d == deviceID {
				found = true
				break
			}
		}
		if !found {
			continue
		}
		tier := rec.Tier
		if tier == "" {
			tier = "pro"
		}
		daysLeft := int(math.Ceil(float64(rec.ExpiresAt-now) / 86400.0))
		if daysLeft < 1 {
			daysLeft = 1
		}
		cand := DeviceLicenseView{
			Tier:         tier,
			Active:       true,
			ExpiresAt:    rec.ExpiresAt,
			DaysLeft:     daysLeft,
			MaxDevices:   rec.MaxDevices,
			BoundDevices: len(rec.Devices),
			CodeMasked:   maskLicenseCode(rec.Code),
		}
		if best == nil || rank[tier] > rank[best.Tier] || rec.ExpiresAt > best.ExpiresAt {
			c := cand
			best = &c
		}
	}
	h.mu.RUnlock()
	if best != nil {
		return *best
	}
	if isUnlimitedDevice(deviceID) {
		return DeviceLicenseView{
			Tier: "pro", Active: true, ExpiresAt: 0, DaysLeft: 9999,
			MaxDevices: 99, BoundDevices: 1, CodeMasked: "VIP",
		}
	}
	return DeviceLicenseView{Tier: "free", Active: false, MaxDevices: 1, BoundDevices: 1}
}

func (h *Hub) getUsage(deviceID string) *DeviceUsage {
	h.mu.RLock()
	u := h.usage[deviceID]
	h.mu.RUnlock()
	if u != nil {
		return u
	}
	h.mu.Lock()
	defer h.mu.Unlock()
	if u = h.usage[deviceID]; u == nil {
		u = &DeviceUsage{month: currentMonth()}
		h.usage[deviceID] = u
	}
	return u
}

func (h *Hub) quotaStatus(deviceID string) QuotaStatus {
	month, inB, outB, _ := h.getUsage(deviceID).snapshot()
	total := inB + outB
	lic := h.deviceLicense(deviceID)
	unlimited := isUnlimitedDevice(deviceID)
	limit := tierQuotaBytes(lic.Tier)
	if unlimited {
		limit = 0
	}
	floor := limit > 0 && !unlimited && total >= limit
	fk := 0
	if floor {
		fk = int(floorBytesPerSec() * 8.0 / 1000.0)
	}
	return QuotaStatus{
		Tier:       lic.Tier,
		Month:      month,
		UsedBytes:  total,
		LimitBytes: limit,
		Floor:      floor,
		FloorKbps:  fk,
	}
}

func (h *Hub) turnConfig(deviceID string) map[string]any {
	if h.quotaStatus(deviceID).Floor {
		return map[string]any{}
	}
	secret := strings.TrimSpace(os.Getenv("RUNFOLD_TURN_SECRET"))
	rawURLs := strings.TrimSpace(os.Getenv("RUNFOLD_TURN_URLS"))
	if relaySecret == "" || secret == "" || rawURLs == "" {
		return map[string]any{}
	}
	var urls []string
	for _, s := range strings.Split(rawURLs, ",") {
		u := strings.TrimSpace(s)
		if strings.HasPrefix(u, "turn:") || strings.HasPrefix(u, "turns:") {
			urls = append(urls, u)
		}
	}
	if len(urls) == 0 {
		return map[string]any{}
	}
	expires := time.Now().Unix() + 900
	sum := sha256.Sum256([]byte(deviceID))
	user := strconv.FormatInt(expires, 10) + ":" + hex.EncodeToString(sum[:8])
	mac := hmac.New(sha1.New, []byte(secret))
	_, _ = mac.Write([]byte(user))
	cred := base64.StdEncoding.EncodeToString(mac.Sum(nil))
	return map[string]any{
		"expires":    expires,
		"urls":       urls,
		"username":   user,
		"credential": cred,
	}
}

func checkSecret(r *http.Request) bool {
	if relaySecret == "" {
		return true
	}
	supplied := r.Header.Get("X-Runfold-Relay-Key")
	if supplied == "" {
		supplied = r.URL.Query().Get("secret")
	}
	return subtle.ConstantTimeCompare([]byte(supplied), []byte(relaySecret)) == 1
}

func writeJSON(w http.ResponseWriter, status int, payload any) {
	w.Header().Set("Content-Type", "application/json")
	w.Header().Set("Access-Control-Allow-Origin", "*")
	w.WriteHeader(status)
	_ = json.NewEncoder(w).Encode(payload)
}

func (h *Hub) proxyToDevice(dev *ConnectedDevice, method, path, query string, headers map[string]string, body []byte, timeout time.Duration) (HTTPResMsg, error) {
	reqID := randomHex(7)
	ch := make(chan HTTPResMsg, 1)
	dev.mu.Lock()
	dev.pending[reqID] = ch
	dev.mu.Unlock()
	defer func() {
		dev.mu.Lock()
		delete(dev.pending, reqID)
		dev.mu.Unlock()
	}()

	b64 := ""
	if len(body) > 0 {
		b64 = base64.StdEncoding.EncodeToString(body)
	}
	frame := map[string]any{
		"type":     "http_req",
		"req_id":   reqID,
		"method":   method,
		"path":     path,
		"query":    query,
		"headers":  headers,
		"body_b64": b64,
	}
	if err := dev.ws.WriteJSON(frame); err != nil {
		return HTTPResMsg{}, err
	}
	select {
	case res, ok := <-ch:
		if !ok {
			return HTTPResMsg{}, io.ErrUnexpectedEOF
		}
		return res, nil
	case <-time.After(timeout):
		return HTTPResMsg{}, os.ErrDeadlineExceeded
	}
}

func (h *Hub) handleDeviceWS(w http.ResponseWriter, r *http.Request, deviceID string) {
	conn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	sws := &safeWS{conn: conn}
	if !checkSecret(r) {
		sws.CloseCode(4403, "Invalid relay secret")
		return
	}
	conn.SetReadLimit(16 * 1024 * 1024)
	name := r.URL.Query().Get("name")
	if name == "" {
		name = deviceID
	}
	dev := &ConnectedDevice{
		deviceID:      deviceID,
		deviceName:    name,
		ws:            sws,
		connectedAt:   time.Now(),
		pending:       make(map[string]chan HTTPResMsg),
		mobiles:       make(map[*MobileFeed]struct{}),
		pendingStream: make(map[string]*PendingStream),
	}

	h.mu.Lock()
	old := h.devices[deviceID]
	h.devices[deviceID] = dev
	h.mu.Unlock()
	if old != nil {
		old.ws.CloseCode(4000, "Replaced by newer session")
	}

	defer func() {
		h.mu.Lock()
		if h.devices[deviceID] == dev {
			delete(h.devices, deviceID)
		}
		h.mu.Unlock()

		dev.mu.Lock()
		for id, ch := range dev.pending {
			close(ch)
			delete(dev.pending, id)
		}
		for sid, ps := range dev.pendingStream {
			ps.finish()
			delete(dev.pendingStream, sid)
		}
		mobiles := make([]*MobileFeed, 0, len(dev.mobiles))
		for m := range dev.mobiles {
			mobiles = append(mobiles, m)
		}
		dev.mu.Unlock()
		for _, m := range mobiles {
			m.close()
		}
		_ = conn.Close()
	}()

	if err := sws.WriteJSON(map[string]any{
		"type":         "registered",
		"device_id":    deviceID,
		"stream_proxy": true,
		"stun":         stunURLs(),
		"turn":         h.turnConfig(deviceID),
		"quota":        h.quotaStatus(deviceID),
		"license":      h.deviceLicense(deviceID),
	}); err != nil {
		return
	}

	for {
		_, data, err := conn.ReadMessage()
		if err != nil {
			return
		}
		var msg map[string]any
		if err := json.Unmarshal(data, &msg); err != nil {
			continue
		}
		switch msg["type"] {
		case "ping":
			_ = sws.WriteJSON(map[string]any{
				"type":    "pong",
				"ts":      float64(time.Now().UnixNano()) / 1e9,
				"stun":    stunURLs(),
				"turn":    h.turnConfig(deviceID),
				"quota":   h.quotaStatus(deviceID),
				"license": h.deviceLicense(deviceID),
			})
		case "http_res":
			reqID, _ := msg["req_id"].(string)
			dev.mu.Lock()
			ch := dev.pending[reqID]
			delete(dev.pending, reqID)
			dev.mu.Unlock()
			if ch != nil {
				var parsed HTTPResMsg
				_ = json.Unmarshal(data, &parsed)
				ch <- parsed
			}
		case "event":
			if payload, ok := msg["payload"].(map[string]any); ok {
				b, err := json.Marshal(payload)
				if err != nil {
					continue
				}
				kind, _ := payload["type"].(string)
				frame := string(b)
				dev.mu.Lock()
				for feed := range dev.mobiles {
					feed.enqueue(frame, kind)
				}
				dev.mu.Unlock()
			}
		}
	}
}

func (h *Hub) handlePCStreamWS(w http.ResponseWriter, r *http.Request, deviceID, streamID string) {
	conn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	sws := &safeWS{conn: conn}
	if !checkSecret(r) {
		sws.CloseCode(4403, "Invalid relay secret")
		return
	}
	conn.SetReadLimit(16 * 1024 * 1024)

	h.mu.RLock()
	dev := h.devices[deviceID]
	h.mu.RUnlock()
	if dev == nil {
		sws.CloseCode(4404, "Device offline")
		return
	}
	dev.mu.Lock()
	ps := dev.pendingStream[streamID]
	dev.mu.Unlock()
	if ps == nil {
		sws.CloseCode(4404, "Stream expired")
		return
	}
	select {
	case ps.ready <- sws:
	default:
		sws.CloseCode(4409, "Stream already bound")
		return
	}
	<-ps.done
	_ = conn.Close()
}

func (h *Hub) pumpStream(src, dst *safeWS, deviceID string, toMobile bool) {
	usage := h.getUsage(deviceID)
	var nextSend time.Time
	for {
		mt, data, err := src.conn.ReadMessage()
		if err != nil {
			return
		}
		n := int64(len(data))
		if toMobile {
			usage.record(0, n)
			if mt == websocket.BinaryMessage && n > 1024 && h.quotaStatus(deviceID).Floor {
				now := time.Now()
				if nextSend.After(now) {
					wait := nextSend.Sub(now)
					if wait > 350*time.Millisecond {
						wait = 350 * time.Millisecond
					}
					time.Sleep(wait)
				}
				bps := floorBytesPerSec()
				nextSend = time.Now().Add(time.Duration(float64(n) / bps * float64(time.Second)))
			}
		} else {
			usage.record(n, 0)
		}
		if err := dst.WriteMessage(mt, data); err != nil {
			return
		}
	}
}

func (h *Hub) handleMobileStreamWS(w http.ResponseWriter, r *http.Request, deviceID string) {
	h.mu.RLock()
	dev := h.devices[deviceID]
	h.mu.RUnlock()
	if dev == nil {
		http.Error(w, "Device offline", http.StatusServiceUnavailable)
		return
	}
	if int(dev.activeStreams.Load()) >= maxStreams {
		http.Error(w, "Too many active streams", http.StatusTooManyRequests)
		return
	}

	streamID := randomHex(16)
	ps := &PendingStream{
		ready: make(chan *safeWS, 1),
		done:  make(chan struct{}),
	}
	dev.mu.Lock()
	dev.pendingStream[streamID] = ps
	dev.mu.Unlock()
	cleanup := func() {
		dev.mu.Lock()
		delete(dev.pendingStream, streamID)
		dev.mu.Unlock()
		ps.finish()
	}

	if err := dev.ws.WriteJSON(map[string]any{"type": "open_stream", "stream_id": streamID}); err != nil {
		cleanup()
		http.Error(w, "PC unreachable", http.StatusBadGateway)
		return
	}

	var pcWS *safeWS
	select {
	case pcWS = <-ps.ready:
	case <-ps.done:
		cleanup()
		http.Error(w, "PC disconnected", http.StatusBadGateway)
		return
	case <-time.After(streamTimeout):
		cleanup()
		http.Error(w, "PC stream handshake timeout", http.StatusGatewayTimeout)
		return
	}

	mobConn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		cleanup()
		return
	}
	mobConn.SetReadLimit(16 * 1024 * 1024)
	mobWS := &safeWS{conn: mobConn}

	dev.activeStreams.Add(1)
	h.getUsage(deviceID).incSession()
	defer func() {
		dev.activeStreams.Add(-1)
		cleanup()
		_ = mobConn.Close()
	}()

	done := make(chan struct{}, 2)
	go func() { h.pumpStream(pcWS, mobWS, deviceID, true); done <- struct{}{} }()
	go func() { h.pumpStream(mobWS, pcWS, deviceID, false); done <- struct{}{} }()
	<-done
}

func (h *Hub) handleMobileEventsWS(w http.ResponseWriter, r *http.Request, deviceID string) {
	conn, err := upgrader.Upgrade(w, r, nil)
	if err != nil {
		return
	}
	sws := &safeWS{conn: conn}
	h.mu.RLock()
	dev := h.devices[deviceID]
	h.mu.RUnlock()
	if dev == nil {
		sws.CloseCode(4404, "Device offline")
		return
	}
	pin := r.URL.Query().Get("pin")
	probe, err := h.proxyToDevice(dev, "GET", "/api/runs/stats", "", map[string]string{
		"X-AutoForge-Pin": pin,
		"X-Forwarded-For": "cloud-relay",
	}, nil, 10*time.Second)
	if err != nil {
		sws.CloseCode(4502, "PC unreachable")
		return
	}
	if probe.Status < 200 || probe.Status >= 300 {
		sws.CloseCode(4401, "Invalid PIN")
		return
	}
	feed := newMobileFeed(sws)
	dev.mu.Lock()
	dev.mobiles[feed] = struct{}{}
	dev.mu.Unlock()
	defer func() {
		dev.mu.Lock()
		delete(dev.mobiles, feed)
		dev.mu.Unlock()
	}()
	if r.URL.Query().Get("client") == "mobile" {
		feed.enqueue(`{"type":"hello","heartbeat":true}`, "hello")
	}
	feed.serve()
}

var hopByHop = map[string]bool{
	"connection": true, "keep-alive": true, "proxy-authenticate": true,
	"proxy-authorization": true, "te": true, "trailers": true,
	"transfer-encoding": true, "upgrade": true, "host": true, "content-length": true,
}

func (h *Hub) handleProxyHTTP(w http.ResponseWriter, r *http.Request, deviceID, subPath string) {
	if r.Method == http.MethodOptions {
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Access-Control-Allow-Methods", "GET, POST, PUT, DELETE, PATCH, OPTIONS")
		w.Header().Set("Access-Control-Allow-Headers", "*")
		w.WriteHeader(http.StatusNoContent)
		return
	}
	h.mu.RLock()
	dev := h.devices[deviceID]
	h.mu.RUnlock()
	if dev == nil {
		writeJSON(w, http.StatusServiceUnavailable, map[string]string{
			"detail": "PC 设备 " + deviceID + " 当前离线，请检查电脑端 Runfold 是否运行",
		})
		return
	}
	body, err := io.ReadAll(io.LimitReader(r.Body, 16*1024*1024))
	if err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "读取请求体失败"})
		return
	}
	headers := make(map[string]string, len(r.Header)+1)
	for k, vals := range r.Header {
		if !hopByHop[strings.ToLower(k)] && len(vals) > 0 {
			headers[k] = vals[0]
		}
	}
	if xff := r.Header.Get("X-Forwarded-For"); xff != "" {
		headers["X-Forwarded-For"] = xff
	} else {
		headers["X-Forwarded-For"] = r.RemoteAddr
	}
	targetPath := "/" + strings.TrimLeft(subPath, "/")
	res, err := h.proxyToDevice(dev, r.Method, targetPath, r.URL.RawQuery, headers, body, proxyTimeout)
	if err != nil {
		if err == os.ErrDeadlineExceeded {
			writeJSON(w, http.StatusGatewayTimeout, map[string]string{"detail": "PC 端响应超时"})
		} else {
			writeJSON(w, http.StatusBadGateway, map[string]string{"detail": "中继转发失败"})
		}
		return
	}
	var outBytes []byte
	if res.BodyB64 != "" {
		outBytes, _ = base64.StdEncoding.DecodeString(res.BodyB64)
	}
	if strings.HasPrefix(targetPath, "/api/remote/frame") ||
		strings.HasPrefix(targetPath, "/api/remote/files/") ||
		strings.HasPrefix(targetPath, "/api/remote/clipboard/download") {
		h.getUsage(deviceID).record(int64(len(body)), int64(len(outBytes)))
	}
	w.Header().Set("Access-Control-Allow-Origin", "*")
	for k, v := range res.Headers {
		kl := strings.ToLower(k)
		if !hopByHop[kl] && !strings.HasPrefix(kl, "access-control-") {
			w.Header().Set(k, v)
		}
	}
	status := res.Status
	if status == 0 {
		status = http.StatusOK
	}
	w.WriteHeader(status)
	_, _ = w.Write(outBytes)
}

func (h *Hub) handleAdminGenerateLicenses(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !checkAdmin(r) {
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "管理员密钥无效"})
		return
	}
	var req struct {
		Count      int    `json:"count"`
		Tier       string `json:"tier"`
		Days       int    `json:"days"`
		MaxDevices int    `json:"max_devices"`
		Note       string `json:"note"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 16*1024)).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "请求参数错误"})
		return
	}
	if req.Count < 1 {
		req.Count = 1
	}
	if req.Count > 200 {
		req.Count = 200
	}
	if req.Tier != "pro" && req.Tier != "ultra" {
		req.Tier = "pro"
	}
	if req.Days < 1 {
		req.Days = 30
	}
	if req.Days > 3650 {
		req.Days = 3650
	}
	if req.MaxDevices < 1 {
		req.MaxDevices = 3
	}
	if req.MaxDevices > 50 {
		req.MaxDevices = 50
	}
	now := time.Now().Unix()
	codes := make([]string, 0, req.Count)
	created := make([]*LicenseRecord, 0, req.Count)
	h.mu.Lock()
	for i := 0; i < req.Count; i++ {
		code := makeLicenseCode(req.Tier)
		for h.licenses[code] != nil {
			code = makeLicenseCode(req.Tier)
		}
		rec := &LicenseRecord{
			Code:       code,
			Tier:       req.Tier,
			Days:       req.Days,
			MaxDevices: req.MaxDevices,
			CreatedAt:  now,
			Note:       req.Note,
			Devices:    []string{},
		}
		h.licenses[code] = rec
		codes = append(codes, code)
		created = append(created, rec)
	}
	h.saveLicensesLocked()
	h.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":       true,
		"count":    len(codes),
		"codes":    codes,
		"licenses": created,
	})
}

func (h *Hub) handleAdminListLicenses(w http.ResponseWriter, r *http.Request) {
	if !checkAdmin(r) {
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "管理员密钥无效"})
		return
	}
	now := time.Now().Unix()
	h.mu.RLock()
	items := make([]*LicenseRecord, 0, len(h.licenses))
	active, unused, revoked := 0, 0, 0
	for _, rec := range h.licenses {
		cp := *rec
		items = append(items, &cp)
		if rec.Revoked {
			revoked++
		} else if rec.ActivatedAt == 0 {
			unused++
		} else if rec.ExpiresAt > now {
			active++
		}
	}
	h.mu.RUnlock()
	sort.Slice(items, func(i, j int) bool { return items[i].CreatedAt > items[j].CreatedAt })
	writeJSON(w, http.StatusOK, map[string]any{
		"ok": true,
		"summary": map[string]int{
			"total":   len(items),
			"active":  active,
			"unused":  unused,
			"revoked": revoked,
		},
		"licenses": items,
	})
}

func (h *Hub) handleAdminRevokeLicense(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !checkAdmin(r) {
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "管理员密钥无效"})
		return
	}
	var req struct {
		Code string `json:"code"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "请求参数错误"})
		return
	}
	code := strings.ToUpper(strings.TrimSpace(req.Code))
	h.mu.Lock()
	rec := h.licenses[code]
	if rec == nil {
		h.mu.Unlock()
		writeJSON(w, http.StatusNotFound, map[string]string{"detail": "卡密不存在"})
		return
	}
	rec.Revoked = true
	h.saveLicensesLocked()
	h.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "code": code, "revoked": true})
}

func (h *Hub) handleAdminExtendLicense(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !checkAdmin(r) {
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "管理员密钥无效"})
		return
	}
	var req struct {
		Code    string `json:"code"`
		AddDays int    `json:"add_days"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "请求参数错误"})
		return
	}
	if req.AddDays < 1 || req.AddDays > 3650 {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "延期天数需在 1-3650 之间"})
		return
	}
	code := strings.ToUpper(strings.TrimSpace(req.Code))
	now := time.Now().Unix()
	h.mu.Lock()
	rec := h.licenses[code]
	if rec == nil {
		h.mu.Unlock()
		writeJSON(w, http.StatusNotFound, map[string]string{"detail": "卡密不存在"})
		return
	}
	rec.Revoked = false
	if rec.ActivatedAt == 0 {
		rec.Days += req.AddDays
	} else {
		base := rec.ExpiresAt
		if base < now {
			base = now
		}
		rec.ExpiresAt = base + int64(req.AddDays)*86400
		rec.Days += req.AddDays
	}
	h.saveLicensesLocked()
	cp := *rec
	h.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "license": cp})
}

func (h *Hub) handleAdminUnbindLicense(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !checkAdmin(r) {
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "管理员密钥无效"})
		return
	}
	var req struct {
		Code     string `json:"code"`
		DeviceID string `json:"device_id"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "请求参数错误"})
		return
	}
	code := strings.ToUpper(strings.TrimSpace(req.Code))
	target := strings.TrimSpace(req.DeviceID)
	h.mu.Lock()
	rec := h.licenses[code]
	if rec == nil {
		h.mu.Unlock()
		writeJSON(w, http.StatusNotFound, map[string]string{"detail": "卡密不存在"})
		return
	}
	if target == "" {
		rec.Devices = []string{}
	} else {
		next := make([]string, 0, len(rec.Devices))
		for _, d := range rec.Devices {
			if d != target {
				next = append(next, d)
			}
		}
		rec.Devices = next
	}
	h.saveLicensesLocked()
	cp := *rec
	h.mu.Unlock()
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "license": cp})
}

func (h *Hub) handleAdminDevices(w http.ResponseWriter, r *http.Request) {
	if !checkAdmin(r) {
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "管理员密钥无效"})
		return
	}
	seen := make(map[string]struct{})
	h.mu.RLock()
	for id := range h.devices {
		seen[id] = struct{}{}
	}
	for id := range h.usage {
		seen[id] = struct{}{}
	}
	type devRow struct {
		DeviceID       string            `json:"device_id"`
		DeviceName     string            `json:"device_name"`
		Online         bool              `json:"online"`
		UptimeSec      int64             `json:"uptime_sec"`
		ActiveStreams  int32             `json:"active_streams"`
		StreamSessions int64             `json:"stream_sessions"`
		Quota          QuotaStatus       `json:"quota"`
		License        DeviceLicenseView `json:"license"`
	}
	ids := make([]string, 0, len(seen))
	for id := range seen {
		ids = append(ids, id)
	}
	h.mu.RUnlock()

	rows := make([]devRow, 0, len(ids))
	for _, id := range ids {
		h.mu.RLock()
		dev := h.devices[id]
		h.mu.RUnlock()
		_, _, _, sess := h.getUsage(id).snapshot()
		row := devRow{
			DeviceID:       id,
			DeviceName:     id,
			StreamSessions: sess,
			Quota:          h.quotaStatus(id),
			License:        h.deviceLicense(id),
		}
		if dev != nil {
			row.DeviceName = dev.deviceName
			row.Online = true
			row.UptimeSec = int64(time.Since(dev.connectedAt).Seconds())
			row.ActiveStreams = dev.activeStreams.Load()
		}
		rows = append(rows, row)
	}
	sort.Slice(rows, func(i, j int) bool {
		if rows[i].Online != rows[j].Online {
			return rows[i].Online
		}
		return rows[i].Quota.UsedBytes > rows[j].Quota.UsedBytes
	})
	writeJSON(w, http.StatusOK, map[string]any{"ok": true, "devices": rows})
}

func (h *Hub) handleRedeemLicense(w http.ResponseWriter, r *http.Request) {
	if r.Method == http.MethodOptions {
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.Header().Set("Access-Control-Allow-Methods", "POST, OPTIONS")
		w.Header().Set("Access-Control-Allow-Headers", "*")
		w.WriteHeader(http.StatusNoContent)
		return
	}
	if r.Method != http.MethodPost {
		http.Error(w, "method not allowed", http.StatusMethodNotAllowed)
		return
	}
	if !checkSecret(r) {
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "中继密钥校验失败"})
		return
	}
	var req struct {
		Code       string `json:"code"`
		DeviceID   string `json:"device_id"`
		DeviceName string `json:"device_name"`
	}
	if err := json.NewDecoder(io.LimitReader(r.Body, 4096)).Decode(&req); err != nil {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "请求参数错误"})
		return
	}
	code := strings.ToUpper(strings.TrimSpace(req.Code))
	deviceID := strings.TrimSpace(req.DeviceID)
	if len(code) < 6 || len(deviceID) < 3 {
		writeJSON(w, http.StatusBadRequest, map[string]string{"detail": "请输入有效的卡密与设备标识"})
		return
	}
	now := time.Now().Unix()
	h.mu.Lock()
	rec := h.licenses[code]
	if rec == nil {
		h.mu.Unlock()
		writeJSON(w, http.StatusNotFound, map[string]string{"detail": "卡密无效，请核对后重试"})
		return
	}
	if rec.Revoked {
		h.mu.Unlock()
		writeJSON(w, http.StatusForbidden, map[string]string{"detail": "该卡密已作废"})
		return
	}
	if rec.ActivatedAt == 0 {
		rec.ActivatedAt = now
		days := rec.Days
		if days < 1 {
			days = 30
		}
		rec.ExpiresAt = now + int64(days)*86400
	} else if rec.ExpiresAt <= now {
		h.mu.Unlock()
		writeJSON(w, http.StatusGone, map[string]string{"detail": "该卡密已过期"})
		return
	}
	already := false
	for _, d := range rec.Devices {
		if d == deviceID {
			already = true
			break
		}
	}
	if !already {
		maxD := rec.MaxDevices
		if maxD < 1 {
			maxD = 1
		}
		if len(rec.Devices) >= maxD {
			h.mu.Unlock()
			writeJSON(w, http.StatusConflict, map[string]string{"detail": "该卡密已达到最大绑定设备数（" + strconv.Itoa(maxD) + " 台）"})
			return
		}
		rec.Devices = append(rec.Devices, deviceID)
	}
	h.saveLicensesLocked()
	dev := h.devices[deviceID]
	h.mu.Unlock()

	lic := h.deviceLicense(deviceID)
	quota := h.quotaStatus(deviceID)
	if dev != nil {
		_ = dev.ws.WriteJSON(map[string]any{
			"type":    "pong",
			"ts":      float64(time.Now().UnixNano()) / 1e9,
			"stun":    stunURLs(),
			"turn":    h.turnConfig(deviceID),
			"quota":   quota,
			"license": lic,
		})
	}
	writeJSON(w, http.StatusOK, map[string]any{
		"ok":      true,
		"license": lic,
		"quota":   quota,
	})
}

func (h *Hub) ServeHTTP(w http.ResponseWriter, r *http.Request) {
	path := r.URL.Path
	switch {
	case path == "/health":
		h.mu.RLock()
		online := len(h.devices)
		streams := int32(0)
		for _, d := range h.devices {
			streams += d.activeStreams.Load()
		}
		h.mu.RUnlock()
		writeJSON(w, http.StatusOK, map[string]any{
			"status":         "ok",
			"service":        "Runfold Cloud Relay Hub (Go)",
			"version":        "2.2.0",
			"online_devices": online,
			"active_streams": streams,
		})
	case path == "/metrics":
		h.mu.RLock()
		online := len(h.devices)
		streams := int32(0)
		for _, d := range h.devices {
			streams += d.activeStreams.Load()
		}
		var totalIn, totalOut int64
		tracked := len(h.usage)
		for _, u := range h.usage {
			_, inB, outB, _ := u.snapshot()
			totalIn += inB
			totalOut += outB
		}
		h.mu.RUnlock()
		writeJSON(w, http.StatusOK, map[string]any{
			"month":             currentMonth(),
			"online_devices":    online,
			"active_streams":    streams,
			"tracked_devices":   tracked,
			"relay_bytes_in":    totalIn,
			"relay_bytes_out":   totalOut,
			"relay_bytes_total": totalIn + totalOut,
			"free_quota_bytes":  freeQuotaBytes(),
		})
	case path == "/admin" || path == "/admin/":
		w.Header().Set("Content-Type", "text/html; charset=utf-8")
		w.Header().Set("Cache-Control", "no-store")
		w.WriteHeader(http.StatusOK)
		_, _ = w.Write(adminHTML)
	case path == "/api/admin/licenses/generate":
		h.handleAdminGenerateLicenses(w, r)
	case path == "/api/admin/licenses":
		h.handleAdminListLicenses(w, r)
	case path == "/api/admin/licenses/revoke":
		h.handleAdminRevokeLicense(w, r)
	case path == "/api/admin/licenses/extend":
		h.handleAdminExtendLicense(w, r)
	case path == "/api/admin/licenses/unbind":
		h.handleAdminUnbindLicense(w, r)
	case path == "/api/admin/devices":
		h.handleAdminDevices(w, r)
	case path == "/api/licenses/redeem":
		h.handleRedeemLicense(w, r)
	case strings.HasPrefix(path, "/api/devices/"):
		rest := strings.TrimPrefix(path, "/api/devices/")
		parts := strings.Split(rest, "/")
		if len(parts) == 2 && parts[1] == "license" {
			id := parts[0]
			writeJSON(w, http.StatusOK, map[string]any{
				"device_id": id,
				"license":   h.deviceLicense(id),
				"quota":     h.quotaStatus(id),
			})
			return
		}
		if len(parts) == 2 && parts[1] == "status" {
			id := parts[0]
			h.mu.RLock()
			dev := h.devices[id]
			h.mu.RUnlock()
			if dev == nil {
				writeJSON(w, http.StatusOK, map[string]any{"device_id": id, "online": false, "quota": h.quotaStatus(id)})
				return
			}
			dev.mu.Lock()
			subs := len(dev.mobiles)
			dev.mu.Unlock()
			writeJSON(w, http.StatusOK, map[string]any{
				"device_id":          dev.deviceID,
				"device_name":        dev.deviceName,
				"online":             true,
				"uptime_sec":         int64(time.Since(dev.connectedAt).Seconds()),
				"mobile_subscribers": subs,
				"active_streams":     dev.activeStreams.Load(),
				"quota":              h.quotaStatus(id),
			})
			return
		}
		if len(parts) == 2 && parts[1] == "metrics" {
			id := parts[0]
			h.mu.RLock()
			_, online := h.devices[id]
			h.mu.RUnlock()
			month, inB, outB, sess := h.getUsage(id).snapshot()
			writeJSON(w, http.StatusOK, map[string]any{
				"device_id":         id,
				"online":            online,
				"month":             month,
				"relay_bytes_in":    inB,
				"relay_bytes_out":   outB,
				"relay_bytes_total": inB + outB,
				"stream_sessions":   sess,
				"quota":             h.quotaStatus(id),
			})
			return
		}
		http.NotFound(w, r)
	case strings.HasPrefix(path, "/ws/device/"):
		id := strings.TrimPrefix(path, "/ws/device/")
		if id == "" || strings.Contains(id, "/") {
			http.NotFound(w, r)
			return
		}
		h.handleDeviceWS(w, r, id)
	case strings.HasPrefix(path, "/ws/stream/"):
		rest := strings.TrimPrefix(path, "/ws/stream/")
		parts := strings.Split(rest, "/")
		if len(parts) != 2 || parts[0] == "" || parts[1] == "" {
			http.NotFound(w, r)
			return
		}
		h.handlePCStreamWS(w, r, parts[0], parts[1])
	case strings.HasPrefix(path, "/d/"):
		rest := strings.TrimPrefix(path, "/d/")
		idx := strings.IndexByte(rest, '/')
		if idx <= 0 {
			http.NotFound(w, r)
			return
		}
		deviceID, subPath := rest[:idx], rest[idx:]
		switch subPath {
		case "/ws/events":
			h.handleMobileEventsWS(w, r, deviceID)
		case "/api/remote/stream":
			h.handleMobileStreamWS(w, r, deviceID)
		default:
			h.handleProxyHTTP(w, r, deviceID, subPath)
		}
	default:
		http.NotFound(w, r)
	}
}

func main() {
	port := strings.TrimSpace(os.Getenv("PORT"))
	if port == "" {
		port = "18800"
	}
	hub := newHub()
	srv := &http.Server{
		Addr:              ":" + port,
		Handler:           hub,
		ReadHeaderTimeout: 10 * time.Second,
	}
	log.Printf("Runfold Go Cloud Relay Hub v2.2.0 listening on :%s", port)
	log.Fatal(srv.ListenAndServe())
}
