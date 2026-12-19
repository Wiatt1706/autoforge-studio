"""Wake, follow-up and consent checks. No real audio, model call, or desktop input."""

from playwright.sync_api import expect


def exercise_wake(page):
    # A fresh browser context isolates both the speech stub and saved names/drafts.
    probe = page.context.browser.new_page(locale="zh-CN", reduced_motion="reduce")
    probe.set_default_timeout(4500)
    errors, posts = [], []
    probe.on("pageerror", lambda error: errors.append(str(error)))
    probe.on("request", lambda req: posts.append(req.url) if req.method == "POST" else None)
    probe.add_init_script("""window.rec = null
      window.speak = transcript => rec.onresult({results: [[{transcript}]]})
      window.SpeechRecognition = class {
        start() {
          if (window.rec) throw Error('microphone overlap')
          window.rec = this
          this.onstart?.()
        }
        stop() { speak('查看定时任务'); this.abort() }
        abort() {
          if (window.rec === this) window.rec = null
          this.onend?.()
        }
      }""")

    def click(label):
        probe.get_by_role("button", name=label, exact=True).click()

    def settings():
        click("展开当前对话")
        click("设置")

    dock = probe.locator(".rn-dock")
    name = probe.get_by_label("唤醒名称", exact=True)
    switch = probe.get_by_role("switch", name="语音唤醒")
    field = probe.get_by_label("指令", exact=True)
    try:
        probe.goto(page.url)
        settings()
        expect(switch).not_to_be_checked()
        name.fill("？")
        expect(switch).to_be_disabled()
        name.fill("小爱同学")
        switch.click()
        expect(switch).to_be_checked()
        assert probe.evaluate("window.rec === null")
        click("收回悬浮球")
        expect(dock).to_have_attribute("data-wake", "true")
        assert probe.evaluate("rec.continuous")

        probe.evaluate("speak('和小爱同学说话')")
        expect(dock).to_have_attribute("data-level", "orb")
        probe.evaluate("window.dispatchEvent(new Event('pagehide'))")
        expect(dock).to_have_attribute("data-wake", "false")
        assert probe.evaluate("window.rec === null")
        probe.evaluate("window.dispatchEvent(new Event('pageshow'))")
        expect(dock).to_have_attribute("data-wake", "true")
        probe.evaluate("speak('你好，小爱同学，运行等待测试')")
        expect(dock).to_have_attribute("data-level", "input")
        expect(field).to_have_value("运行等待测试")
        assert probe.evaluate("window.rec === null")

        field.fill("")
        probe.keyboard.press("Escape")
        expect(dock).to_have_attribute("data-wake", "true")
        probe.evaluate("speak('小爱同学！')")
        expect(dock).to_have_attribute("data-voice", "listening")
        assert not probe.evaluate("rec.continuous")
        click("结束收音")
        expect(field).to_have_value("查看定时任务")
        assert not posts, posts

        probe.keyboard.press("Escape")
        expect(dock).to_have_attribute("data-wake", "true")
        probe.evaluate("rec.onerror({ error: 'not-allowed' })")
        expect(dock).to_have_attribute("data-wake", "false")
        click("展开输入框")
        settings()
        expect(switch).not_to_be_checked()
        expect(probe.locator(".rn-wake")).to_contain_text("麦克风权限")
        switch.click()
        expect(switch).to_be_checked()
        probe.reload()
        settings()
        expect(name).to_have_value("小爱同学")
        expect(switch).not_to_be_checked()
        click("收回悬浮球")
        expect(dock).to_have_attribute("data-wake", "false")
        assert probe.evaluate("window.rec === null")
        probe.evaluate("window.SpeechRecognition = window.webkitSpeechRecognition = undefined")
        click("展开输入框")
        settings()
        expect(switch).to_be_disabled()
        expect(probe.locator(".rn-wake")).to_contain_text("当前环境不支持唤醒")
        assert not errors, errors
    finally:
        probe.close()
