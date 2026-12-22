import tempfile, threading, shutil
from pathlib import Path
from eeg_transfer.console import Console, handler, ThreadingHTTPServer
from playwright.sync_api import sync_playwright

with tempfile.TemporaryDirectory() as d, sync_playwright() as pw:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler(Console(Path(d)), "demo"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    b = pw.chromium.launch(executable_path=shutil.which("chromium"))
    p = b.new_page()
    p.set_default_timeout(7000)
    errors = []
    p.on("pageerror", lambda e: errors.append(e))
    p.on("dialog", lambda d: d.accept("Study") if d.type == "prompt" else d.accept())
    p.goto("http://127.0.0.1:%s/" % server.server_port)
    p.fill("#token", "demo")

    def click(t):
        p.get_by_role("button", name=t, exact=True).first.click()

    click("连接")
    click("保存新版本")
    p.wait_for_selector("#history option:nth-child(2)", state="attached")
    click("预览与执行")
    click("确认加入队列")
    p.locator("#view h2").filter(has_text="/ complete").first.wait_for(timeout=30000)
    click("数据管理")
    click("新建子目录")
    p.wait_for_selector("#destination option:nth-child(2)", state="attached")
    p.check("input[name=run]")
    p.select_option("#destination", index=1)
    click("移动所选至此")
    p.locator("#runs td").filter(has_text="Study").first.wait_for()
    click("详情")
    click("继续")
    r = p.locator("[type=range]")
    assert r.evaluate("x=>[x.min,x.max,x.dataset.min]") == ["0", "20", "4"]
    assert "188) 20%" in r.evaluate("x=>x.style.background")
    r.fill("1")
    assert r.input_value() == "4"
    click("结果分析")
    click("保存并分析")
    p.wait_for_selector("#plot .main-svg")
    click("关闭 ×")
    click("生成报告")
    with p.expect_download(timeout=20000) as download:
        click("导出 HTML")
    assert "data:image/png" in download.value.path().read_text()
    click("关闭 ×")
    click("实验方案")
    p.select_option("#protocol", index=2)
    click("加载清单")
    p.wait_for_selector("#list table")
    assert p.locator("#list tr").count() == 55
    assert not errors, errors
    print("Studio browser smoke passed")
    b.close()
    server.shutdown()
