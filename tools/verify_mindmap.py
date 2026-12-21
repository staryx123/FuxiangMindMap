"""Offscreen WebEngine checks using temporary user data, including real restarts."""
import hashlib
import importlib.machinery
import importlib.util
import json
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def worker(phase, data_root, source_root):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    os.environ["QTWEBENGINE_CHROMIUM_FLAGS"] = "--disable-gpu --disable-gpu-compositing --disable-features=CalculateNativeWinOcclusion --disable-backgrounding-occluded-windows --disable-renderer-backgrounding"
    from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent, QImage
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QApplication

    sys.path.insert(0, str(source_root))
    loader = importlib.machinery.SourceFileLoader("mindmap_app", str(source_root / ("app.py" if (source_root / "app.py").exists() else "app.pyw")))
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    loader.exec_module(module)
    app = QApplication([])
    app.setQuitOnLastWindowClosed(False)
    window = module.MindMapWindow(data_root, gallery_root=data_root)
    window.setAttribute(Qt.WA_ShowWithoutActivating, True)
    window.resize(1200, 800)
    window.show()
    window.view.page().setVisible(True)

    def js(code):
        result = []
        window.view.page().runJavaScript(code, result.append)
        deadline = time.monotonic() + 15
        while not result and time.monotonic() < deadline:
            QTest.qWait(20)
        assert result, "JavaScript callback timed out"
        return result[0]

    def wait_for(code):
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if js(code):
                return
            QTest.qWait(30)
        raise AssertionError("Timed out: " + code)

    def state():
        return json.loads(js("window.serializeMindMapState()"))

    def check_search(query, expected_id, drawing=False):
        # Track scrollIntoView, selection and camera while filtering.
        before = state()
        js("window.__searchScrolls=0; window.__oldScroll=Element.prototype.scrollIntoView; Element.prototype.scrollIntoView=function(...args){window.__searchScrolls++; return window.__oldScroll.apply(this,args)}")
        js("document.querySelector('#bubble-search-input').value=" + json.dumps(query) + "; document.querySelector('#bubble-search-input').dispatchEvent(new Event('input'))")
        visible = json.loads(js("JSON.stringify([...document.querySelectorAll('.bubble-index-item')].filter(x=>x.getClientRects().length > 0).map(x=>x.dataset.id))"))
        assert visible == [expected_id], visible
        assert js("window.__searchScrolls") == 0
        after = state()
        assert after == before, "Typing search changed map state"
        js("document.querySelector('#bubble-search-input').value='无匹配关键词123'; document.querySelector('#bubble-search-input').dispatchEvent(new Event('input'))")
        assert js("[...document.querySelectorAll('.bubble-index-item')].every(x=>x.getClientRects().length === 0)")
        assert js("Boolean(document.querySelector('.bubble-search-empty') && document.querySelector('.bubble-search-empty').getClientRects().length > 0)")
        js("document.querySelector('#bubble-search-input').value=''; document.querySelector('#bubble-search-input').dispatchEvent(new Event('input'))")
        assert js("[...document.querySelectorAll('.bubble-index-item')].every(x=>x.getClientRects().length > 0)")
        js("document.querySelector('#bubble-search-input').value=" + json.dumps(query) + "; document.querySelector('#bubble-search-input').dispatchEvent(new Event('input')); [...document.querySelectorAll('.bubble-index-item')].find(x=>x.dataset.id===" + json.dumps(expected_id) + ").click()")
        selected = state()
        if drawing:
            page = next(p for p in selected["drawingPages"] if p["id"] == selected["activePageId"])
            assert page["selectedCardId"] == expected_id
        else:
            assert selected["selectedId"] == expected_id
        js("Element.prototype.scrollIntoView=window.__oldScroll; document.querySelector('#bubble-search-input').value=''; document.querySelector('#bubble-search-input').dispatchEvent(new Event('input'))")

    wait_for("Boolean(window.serializeMindMapState && window.serializeMindMapState())")
    wait_for("document.querySelector('#save-status').textContent === '已保存'")

    if phase == "create":
        js("document.querySelector('#theme-toggle').click()")
        js("document.querySelector('#thought-input').value = '主题：中文与 <符号>\\n第二行'; document.querySelector('#composer').requestSubmit()")
        wait_for("Boolean(document.querySelectorAll('.bubble').length === 1 && document.querySelector('.bubble.selected'))")
        js("document.querySelector('#thought-input').value = '子分支'; document.querySelector('#composer').requestSubmit()")
        wait_for("document.querySelectorAll('.bubble').length === 2")
        before = state()
        assert before["nodes"][1]["parentId"] == before["nodes"][0]["id"]
        coords = json.loads(js("JSON.stringify((() => { const r=document.querySelector('.bubble').getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2] })())"))
        point = QPoint(round(coords[0]), round(coords[1]))
        QTest.mousePress(window.view.focusProxy(), Qt.LeftButton, Qt.NoModifier, point)
        QTest.mouseMove(window.view.focusProxy(), point + QPoint(40, 25), 30)
        QTest.mouseRelease(window.view.focusProxy(), Qt.LeftButton, Qt.NoModifier, point + QPoint(40, 25))
        QTest.qWait(120)
        after = state()
        assert after["nodes"][0]["x"] != before["nodes"][0]["x"], "Drag did not move root"
        QTest.qWait(250)
        stable = state()
        assert stable["nodes"] == after["nodes"], "Monochrome nodes should not drift"
        js("document.querySelector('#zoom-in').click(); document.querySelector('#thought-input').value='关闭时的草稿'")
        QTest.keyClick(window.view.focusProxy(), Qt.Key_S, Qt.ControlModifier)
        wait_for("document.querySelector('#save-status').textContent === '已保存'")
        # No input event: close must capture even a value not queued for autosave.
        js("document.querySelector('#thought-input').value='最后关闭草稿'")
        QTest.qWait(100)
        snapshot = json.dumps(state(), ensure_ascii=False)
        for name in ("expected.json", "close-snapshot.json"):
            (data_root / name).write_text(snapshot, encoding="utf-8")
        if os.environ["QT_QPA_PLATFORM"] == "windows":
            window.view.grab().save(str(ROOT / "artifacts" / "mindmap-monochrome.png"))
    elif phase in ("restart", "moved"):
        expected = json.loads((data_root / "expected.json").read_text(encoding="utf-8"))
        actual = state()
        assert actual == expected, (actual, expected)
        assert actual["nodes"][0]["text"] == "主题：中文与 <符号>\n第二行"
        styles = json.loads(js("JSON.stringify((() => { const b=getComputedStyle(document.querySelector('.bubble')); const l=getComputedStyle(document.querySelector('.connection')); const f=document.querySelector('.footer-actions').getBoundingClientRect(); const c=document.querySelector('.composer').getBoundingClientRect(); return {color:b.color,background:b.backgroundColor,border:b.borderTopColor,filter:b.backdropFilter,shadow:b.boxShadow,animation:b.animationName,line:l.stroke,footer:f.bottom,composer:c.top} })())"))
        assert styles["color"] == styles["border"] == styles["line"] == "rgb(0, 0, 0)", styles
        assert styles["background"] == "rgb(255, 255, 255)" and styles["filter"] == styles["shadow"] == styles["animation"] == "none", styles
        assert styles["footer"] <= styles["composer"], styles
        assert js("document.body.classList.contains('monochrome')")
    elif phase == "interactions":
        check_search("子分支", state()["nodes"][1]["id"])
        # Deleting a parent detaches its child. Undo restores the original relationship.
        before_delete = state()["nodes"]
        root_id, child_id = before_delete[0]["id"], before_delete[1]["id"]
        assert before_delete[1]["parentId"] == root_id
        js("window.__oldConfirm=window.confirm; window.__confirmCalls=0; window.confirm=()=>{window.__confirmCalls++;return false}; document.querySelector('.bubble').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:300,clientY:300})); document.querySelector('#delete-bubble').click()")
        assert js("window.__confirmCalls") == 0, "Bubble deletion should not prompt"
        deleted_nodes = state()["nodes"]
        assert all(n["id"] != root_id for n in deleted_nodes)
        assert next(n for n in deleted_nodes if n["id"] == child_id).get("parentId") is None
        QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        wait_for("JSON.parse(window.serializeMindMapState()).nodes.some(n=>n.id===" + json.dumps(root_id) + ")")
        assert state()["nodes"] == before_delete, "Undo must restore the parent and child relationship"
        js("window.confirm=window.__oldConfirm")
        js("document.querySelectorAll('.bubble')[1].dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,clientX:300,clientY:300})); document.querySelector('#delete-bubble').click()")
        assert len(state()["nodes"]) == 1
        js("document.querySelector('#theme-toggle').click()")
        assert not js("document.body.classList.contains('monochrome')")
        assert js("getComputedStyle(document.querySelector('#app')).backgroundImage.includes('gradient')")
        js("document.querySelector('#thought-input').value='原风格新增'; document.querySelector('#composer').requestSubmit()")
        assert len(state()["nodes"]) == 2
        QTest.qWait(200)
        if os.environ["QT_QPA_PLATFORM"] == "windows":
            window.view.grab().save(str(ROOT / "artifacts" / "mindmap-classic.png"))
    elif phase == "seed-legacy":
        legacy = {"nodes": [{"id": "legacy", "text": "旧缓存内容", "parentId": None,
                              "x": 280, "y": 260, "size": 140, "hue": 240}]}
        js("localStorage.setItem('fuxiang-mindmap-v1', " + json.dumps(json.dumps(legacy, ensure_ascii=False)) + ")")
        window._close_ready = True
    elif phase == "migrate":
        assert state()["nodes"][0]["text"] == "旧缓存内容"
        assert state()["nodes"][0]["x"] == 280
        assert json.loads((data_root / "mindmap.json").read_text(encoding="utf-8"))["nodes"][0]["id"] == "legacy"
    elif phase == "drawing-create":
        # Keep the original bubble workspace intact while exercising the new page model.
        before = state()
        assert len(before["nodes"]) == 2
        tabs = js("document.querySelectorAll('.page-tab').length")
        assert tabs >= 1, tabs
        home_tab = js("Boolean(document.querySelector(\"button.page-tab[data-page-id='home']\"))")
        assert home_tab, "Home tab is missing"
        js("document.querySelector('#add-page').click()")
        wait_for("document.querySelectorAll('.page-tab').length >= 2")
        wait_for("Boolean(document.querySelector('#drawing-board'))")
        page_name = js("JSON.parse(window.serializeMindMapState()).drawingPages.find(p => p.id === JSON.parse(window.serializeMindMapState()).activePageId).name")
        assert page_name == "画图思想", page_name
        js("window.__oldPrompt=window.prompt; window.__promptCalled=false; window.prompt=function(){window.__promptCalled=true;return '复核图页'}")
        assert js("window.prompt() === '复核图页' && window.__promptCalled"), "window.prompt could not be stubbed"
        js("window.__promptCalled=false; document.querySelector('.page-tab.active').dispatchEvent(new MouseEvent('dblclick',{bubbles:true,view:window})); window.prompt=window.__oldPrompt")
        assert js("window.__promptCalled"), "Rename prompt was not invoked by page-tab double-click"
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.name === '复核图页')")
        drawing_id = state()["activePageId"]

        cards = js("document.querySelectorAll('#drawing-cards > .drawing-card[data-id]').length")
        assert cards == 2, f"Expected two initial drawing cards, got {cards}"
        initial_visual = json.loads(js("JSON.stringify((() => { const r=e=>{const x=e.getBoundingClientRect();return {left:x.left,right:x.right,top:x.top,bottom:x.bottom}}; const rects=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id],#add-card')].map(r); const overlaps=(a,b)=>a.left<b.right&&a.right>b.left&&a.top<b.bottom&&a.bottom>b.top; const cards=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')]; const selected=cards.find(e=>e.classList.contains('selected')); const other=cards.find(e=>e!==selected); const cs=e=>getComputedStyle(e); const alpha=s=>{const m=s.match(/rgba?\\(([^)]+)\\)/);return m&&m[1].split(',').length===4?parseFloat(m[1].split(',')[3]):1}; const copy=[...document.querySelectorAll('#bubble-index-list .bubble-index-item')]; const prompt=e=>{const p=e.querySelector('.card-image-placeholder');return Boolean(p&&p.textContent.trim()&&cs(p).display!=='none'&&cs(p).visibility!=='hidden')}; return {navBottom:r(document.querySelector('.page-navigation')).bottom,topbarTop:r(document.querySelector('.topbar')).top,board:r(document.querySelector('#drawing-board')),index:r(document.querySelector('#bubble-index')),footer:r(document.querySelector('.footer-actions')),composer:r(document.querySelector('#composer')),overlaps:[[0,1],[0,2],[1,2]].some(([a,b])=>overlaps(rects[a],rects[b])),selectedBorder:cs(selected).borderTopWidth,selectedColor:cs(selected).borderTopColor,selectedShadow:cs(selected).boxShadow,selectedOutline:cs(selected).outlineStyle+':'+cs(selected).outlineWidth,selectedAlpha:alpha(cs(selected).backgroundColor),otherBorder:cs(other).borderTopWidth,otherShadow:cs(other).boxShadow,otherOutline:cs(other).outlineStyle+':'+cs(other).outlineWidth,indexCount:copy.length,indexDates:copy.map(e=>e.querySelector('.bubble-index-date')?.dateTime),emptyLabels:copy.map(e=>e.querySelector('.bubble-index-copy')?.textContent),areaBackground:cs(selected.querySelector('.card-image-area')).backgroundColor,textBackground:cs(selected.querySelector('.card-text')).backgroundColor,textColor:cs(selected.querySelector('.card-text')).color,placeholderColor:cs(selected.querySelector('.card-image-placeholder')).color,visiblePrompts:cards.map(prompt),cardText:cards.map(e=>e.querySelector('.card-text').textContent)}; })())"))
        assert initial_visual["navBottom"] <= initial_visual["topbarTop"], initial_visual
        assert initial_visual["board"]["right"] <= initial_visual["index"]["left"], initial_visual
        assert initial_visual["board"]["bottom"] <= initial_visual["footer"]["top"], initial_visual
        assert initial_visual["footer"]["bottom"] <= initial_visual["composer"]["top"], initial_visual
        assert not initial_visual["overlaps"], initial_visual
        assert initial_visual["indexCount"] == 2 and all(initial_visual["indexDates"]), initial_visual
        assert initial_visual["emptyLabels"] == ["（无文字）", "（无文字）"], initial_visual
        assert not any(initial_visual["visiblePrompts"]), initial_visual
        assert initial_visual["selectedAlpha"] < 1, initial_visual
        assert (initial_visual["selectedBorder"], initial_visual["selectedShadow"], initial_visual["selectedOutline"]) != (initial_visual["otherBorder"], initial_visual["otherShadow"], initial_visual["otherOutline"]), initial_visual
        assert initial_visual["cardText"] == ["", ""], initial_visual

        js("document.querySelector('#theme-toggle').click()")
        mono_visual = json.loads(js("JSON.stringify((() => { const cards=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')]; const cs=e=>getComputedStyle(e); return {enabled:document.body.classList.contains('monochrome'),borders:cards.map(e=>[cs(e).borderTopWidth,cs(e).borderTopColor]),areas:cards.map(e=>cs(e.querySelector('.card-image-area')).backgroundColor),texts:cards.map(e=>[cs(e.querySelector('.card-text')).backgroundColor,cs(e.querySelector('.card-text')).color]),placeholders:cards.map(e=>cs(e.querySelector('.card-image-placeholder')).color),effects:cards.map(e=>[cs(e).backdropFilter,cs(e).boxShadow,cs(e).animationName,cs(e).filter])}; })())"))
        assert mono_visual["enabled"], mono_visual
        assert all(border[1] == "rgb(0, 0, 0)" for border in mono_visual["borders"]), mono_visual
        assert mono_visual["borders"][0][0] != mono_visual["borders"][1][0], mono_visual
        assert all(area == "rgb(255, 255, 255)" for area in mono_visual["areas"]), mono_visual
        assert all(text == ["rgb(255, 255, 255)", "rgb(0, 0, 0)"] for text in mono_visual["texts"]), mono_visual
        assert all(color == "rgb(0, 0, 0)" for color in mono_visual["placeholders"]), mono_visual
        assert all(effect[0] == effect[1] == effect[2] == effect[3] == "none" for effect in mono_visual["effects"]), mono_visual

        # A card link editor stays outside the card, focuses immediately, and serializes its draft.
        link_card_id = state()["drawingPages"][-1]["selectedCardId"]
        js("document.querySelector('#drawing-cards > .drawing-card.selected .card-link-add').click()")
        wait_for("Boolean(document.querySelector('.card-link-input'))")
        link_editor = json.loads(js("JSON.stringify((() => { const card=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(link_card_id) + "); const row=document.querySelector('.card-link-row'); const input=row?.querySelector('.card-link-input'); const a=card?.getBoundingClientRect(), b=row?.getBoundingClientRect(); return {focused:document.activeElement===input,placeholder:input?.hasAttribute('placeholder'),insideCard:card?.contains(row),cardBottom:a?.bottom,rowTop:b?.top}; })())"))
        assert link_editor["focused"] and not link_editor["placeholder"], link_editor
        assert link_editor["rowTop"] >= link_editor["cardBottom"], link_editor
        js("(() => { const input=document.querySelector('.card-link-input'); input.value='javascript:alert(1)'; input.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:input.value})); })()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(link_card_id) + " && c.link==='javascript:alert(1)'))")
        js("document.querySelector('.card-link-input').dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',bubbles:true,cancelable:true}))")
        wait_for("Boolean([...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(link_card_id) + ")?.querySelector('.card-link.invalid'))")
        invalid_link = json.loads(js("JSON.stringify((() => { const card=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(link_card_id) + "); const link=card?.querySelector('.card-link'); const style=link&&getComputedStyle(link); return {href:link?.hasAttribute('href'),color:style?.color,shadow:style?.boxShadow,plus:Boolean(card?.querySelector('.card-link-add')),minus:Boolean(card?.querySelector('.card-link-remove'))}; })())"))
        assert not invalid_link["href"] and invalid_link["plus"] is False and invalid_link["minus"], invalid_link
        red, green, blue = [int(value.strip()) for value in invalid_link["color"][4:-1].split(",")]
        assert red > green and red > blue, invalid_link
        assert invalid_link["shadow"] == "none", invalid_link
        js("document.querySelector('#drawing-cards > .drawing-card.selected .card-link-remove').click()")
        wait_for("!document.querySelector('#drawing-cards > .drawing-card.selected .card-link') && Boolean(document.querySelector('#drawing-cards > .drawing-card.selected .card-link-add'))")
        js("document.querySelector('#drawing-cards > .drawing-card.selected .card-link-add').click()")
        wait_for("Boolean(document.querySelector('.card-link-input'))")
        js("(() => { const input=document.querySelector('.card-link-input'); input.value='www.example.com'; input.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:input.value})); })()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(link_card_id) + " && c.link && c.link.includes('www.example.com')))")
        # A copied HTTP URL must paste into this editor, not start the image importer.
        url_mime = QMimeData()
        url_mime.setText("https://www.example.com/pasted")
        original_clipboard_reader = window.view._clipboard_mime_data
        window.view._clipboard_mime_data = lambda: url_mime
        try:
            js("document.querySelector('.card-link-input').select()")
            QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
            wait_for("document.querySelector('.card-link-input')?.value === 'https://www.example.com/pasted'")
            assert not js("window.hasPendingImageImports()"), "Pasting a URL into the link editor imported an image"
        finally:
            window.view._clipboard_mime_data = original_clipboard_reader
        js("document.querySelector('.card-link-input').blur()")
        wait_for("Boolean([...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(link_card_id) + ")?.querySelector('.card-link[href]'))")
        valid_link = json.loads(js("JSON.stringify((() => { const card=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(link_card_id) + "); const link=card?.querySelector('.card-link[href]'); const style=link&&getComputedStyle(link); return {href:link?.getAttribute('href'),textDecoration:style?.textDecorationLine,color:style?.color,shadow:style?.boxShadow,plus:Boolean(card?.querySelector('.card-link-add')),minus:Boolean(card?.querySelector('.card-link-remove'))}; })())"))
        assert valid_link["href"].startswith(("https://", "http://")) and "www.example.com" in valid_link["href"], valid_link
        assert "underline" in valid_link["textDecoration"], valid_link
        assert valid_link["color"] == "rgb(0, 0, 0)" and valid_link["shadow"] == "none", valid_link
        assert not valid_link["plus"] and valid_link["minus"], valid_link
        opened_urls = []
        with patch.object(module.QDesktopServices, "openUrl", side_effect=lambda url: opened_urls.append(url.toString()) or True):
            js("document.querySelector('#drawing-cards > .drawing-card.selected .card-link[href]').click()")
            deadline = time.monotonic() + 5
            while not opened_urls and time.monotonic() < deadline:
                QTest.qWait(20)
        assert opened_urls == ["https://www.example.com/pasted"], opened_urls
        assert window.view.url().isLocalFile(), "Opening a link navigated away from the app"
        js("document.querySelector('#theme-toggle').click()")
        assert not js("document.body.classList.contains('monochrome')")
        assert js("(() => { const s=getComputedStyle(document.querySelector('.card-link[href]')); return s.color==='rgb(0, 0, 0)' && s.textDecorationLine.includes('underline') && s.textDecorationThickness==='2px' && parseFloat(s.paddingBottom)>=5; })()"), "Classic links need black text and enough space for a visible underline"

        js("document.querySelector('#drawing-cards > .drawing-card[data-id]').click()")
        assert js("document.querySelector('#drawing-cards > .drawing-card.selected') !== null")
        js("document.querySelector('#thought-input').value='卡片原文'; document.querySelector('#composer').requestSubmit()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.id === JSON.parse(window.serializeMindMapState()).activePageId && p.cards.some(c => c.text === '卡片原文'))")
        assert js("document.querySelector('#thought-input').value === ''"), "Composer should clear after saving card text"
        js("document.querySelector('#drawing-cards > .drawing-card[data-id]').click()")
        assert js("document.querySelector('#thought-input').value === ''"), "Selecting a card must not copy saved text into the composer"
        js("document.querySelector('#drawing-cards > .drawing-card.selected .card-text').dispatchEvent(new MouseEvent('dblclick',{bubbles:true}))")
        assert js("document.querySelector('#drawing-cards > .drawing-card.selected .card-text').contentEditable === 'true'"), "Double-click should enable inline editing"
        js("const text=document.querySelector('#drawing-cards > .drawing-card.selected .card-text'); text.textContent='卡片修订'; text.dispatchEvent(new InputEvent('input',{bubbles:true,inputType:'insertText',data:'卡片修订'}))")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.cards.some(c => c.text === '卡片修订'))")
        js("document.querySelector('#drawing-cards > .drawing-card.selected .card-text').blur()")
        js("document.querySelector('#theme-toggle').click()")
        assert "卡片修订" in json.dumps(state(), ensure_ascii=False), "Switching to monochrome discarded card text"
        js("document.querySelector('#theme-toggle').click()")
        assert "卡片修订" in json.dumps(state(), ensure_ascii=False), "Switching back to the original style discarded card text"
        assert js("document.querySelector('#thought-input').value === ''"), "Style changes repopulated the composer with card text"
        js("document.querySelector('#save-map').click()")
        wait_for("document.querySelector('#save-status').textContent === '已保存'")
        assert any(card["text"] == "卡片修订" for page in state()["drawingPages"] for card in page["cards"])

        # The index should include both populated and empty cards so empty frames remain discoverable.
        index = js("JSON.stringify([...document.querySelectorAll('#bubble-index-list .bubble-index-item')].map(x => x.textContent))")
        assert "卡片修订" in index, index
        page_state = state()
        active = next(page for page in page_state["drawingPages"] if page["id"] == page_state["activePageId"])
        assert any(not card["text"] for card in active["cards"]), active

        # Stub confirm before every deletion so offscreen dialogs cannot block.
        js("window.__savedConfirm=window.confirm; window.__confirmCalls=0; window.__confirmAnswer=false; window.confirm=()=>{window.__confirmCalls++;return window.__confirmAnswer}")
        js("document.querySelector('#add-card').click()")
        temp_id = state()["drawingPages"][-1]["selectedCardId"]
        js("document.querySelector('#thought-input').value='换行原文'; document.querySelector('#composer').requestSubmit()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.text==='换行原文'))")
        assert js("Boolean(document.querySelector('.drawing-card.selected .card-actions .card-link-add'))")
        assert js("!document.querySelector('.card-newline')"), "Newline button must be removed"
        js("document.querySelector('#thought-input').value='换行原文'; document.querySelector('#thought-input').focus()")
        QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        wait_for("document.querySelector('#thought-input').value === " + json.dumps("换行原文\n"))
        js("document.querySelector('#thought-input').value += '续写'; document.querySelector('#thought-input').focus()")
        QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Return)
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.text===" + json.dumps("换行原文\n续写") + "))")
        assert js("document.querySelector('#thought-input').value === ''")
        js("document.querySelector('#thought-input').value='已有草稿'; document.querySelector('#thought-input').focus()")
        QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Return, Qt.KeyboardModifier.ShiftModifier)
        wait_for("document.querySelector('#thought-input').value === " + json.dumps("已有草稿\n"))
        js("document.querySelector('#thought-input').value += '续写'; document.querySelector('#thought-input').focus()")
        QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Return)
        wait_for("document.querySelector('#thought-input').value === ''")
        original = next(c for p in state()["drawingPages"] for c in p["cards"] if c["id"] == temp_id)
        assert "已有草稿" in original["text"] and "续写" in original["text"], original
        check_search("续写", temp_id, drawing=True)
        for route in ("corner", "context"):
            def trigger_delete():
                if route == "corner":
                    js("document.querySelector('.drawing-card.selected .card-delete').click()")
                else:
                    js("document.querySelector('.drawing-card.selected').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:400,clientY:200})); document.querySelector('#delete-bubble').click()")
            calls = js("window.__confirmCalls")
            js("window.__confirmAnswer=false")
            trigger_delete()
            assert js("window.__confirmCalls") == calls + 1
            assert any(c["id"] == temp_id for p in state()["drawingPages"] for c in p["cards"])
            js("window.__confirmAnswer=true")
            trigger_delete()
            wait_for("!JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(temp_id) + "))")
            QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
            wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(temp_id) + "))")
            restored = next(c for p in state()["drawingPages"] for c in p["cards"] if c["id"] == temp_id)
            assert restored == original, (restored, original)
            js("[...document.querySelectorAll('.drawing-card')].find(c=>c.dataset.id===" + json.dumps(temp_id) + ").click()")
        js("document.querySelector('.drawing-card.selected .card-delete').click(); window.confirm=window.__savedConfirm")
        wait_for("!JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(temp_id) + "))")
        assert len(next(page for page in state()["drawingPages"] if page["id"] == drawing_id)["cards"]) == 2

        js("document.querySelector('#add-card').click()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.find(p => p.id === JSON.parse(window.serializeMindMapState()).activePageId).cards.length === 3")

        # Image drops use the native bridge; the imported asset must live below the temp data root.
        def png_chunk(kind, payload):
            body = kind + payload
            return struct.pack(">I", len(payload)) + body + struct.pack(">I", zlib.crc32(body) & 0xffffffff)
        png = (b"\x89PNG\r\n\x1a\n" + png_chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 6, 0, 0, 0))
               + png_chunk(b"IDAT", zlib.compress(b"\x00\xff\x00\x00\xff")) + png_chunk(b"IEND", b""))
        source_image = data_root.parent / "drawing-source.png"
        source_image.write_bytes(png)
        import_result = json.loads(window.bridge.importImage(json.dumps({"sourcePath": str(source_image)})))
        assert import_result["ok"], import_result
        image_path = Path(import_result["url"].replace("file:///", "", 1))
        assert image_path.exists(), image_path
        assert import_result["image"].startswith("images/"), import_result

        # Exercise the host's Explorer-drop route, including QWidget position-to-card hit testing.
        drop_position = json.loads(js("JSON.stringify((() => { const r=document.querySelector('#drawing-cards > .drawing-card.selected').getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2] })())"))
        mime = QMimeData()
        mime.setUrls([QUrl.fromLocalFile(str(source_image))])
        point = QPoint(round(drop_position[0]), round(drop_position[1]))
        drag_enter = QDragEnterEvent(point, Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window.view, drag_enter)
        assert drag_enter.isAccepted(), "Native image drag-enter was not accepted"
        drop = QDropEvent(QPointF(point), Qt.CopyAction, mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window.view, drop)
        assert drop.isAccepted(), "Native image drop was not accepted"
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.cards.some(c => c.image))")
        wait_for("!window.hasPendingImageImports()")
        wait_for("Boolean(document.querySelector('#drawing-cards > .drawing-card img')?.complete && document.querySelector('#drawing-cards > .drawing-card img').naturalWidth > 0)")

        # A single Explorer drop containing several files appends them to the same card.
        # Keep the first legacy-compatible image and verify all four tiles are present together.
        multi_card_id = next(page for page in state()["drawingPages"] if page["id"] == drawing_id)["selectedCardId"]
        first_image = next(card["image"] for page in state()["drawingPages"] for card in page["cards"]
                           if card["id"] == multi_card_id)
        multi_sources = []
        for index, color in enumerate(("green", "blue", "yellow")):
            path = data_root.parent / f"drawing-source-{index}.png"
            sample = QImage(4, 4, QImage.Format.Format_ARGB32)
            sample.fill(getattr(Qt.GlobalColor, color))
            assert sample.save(str(path))
            multi_sources.append(path)
        multi_position = json.loads(js("JSON.stringify((() => { const e=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(multi_card_id) + "); const r=e.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2] })())"))
        multi_mime = QMimeData()
        multi_mime.setUrls([QUrl.fromLocalFile(str(path)) for path in multi_sources])
        multi_point = QPoint(round(multi_position[0]), round(multi_position[1]))
        multi_enter = QDragEnterEvent(multi_point, Qt.CopyAction, multi_mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window.view, multi_enter)
        assert multi_enter.isAccepted(), "Multi-file native image drag-enter was not accepted"
        multi_drop = QDropEvent(QPointF(multi_point), Qt.CopyAction, multi_mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window.view, multi_drop)
        assert multi_drop.isAccepted(), "Multi-file native image drop was not accepted"
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.cards.some(c => c.id === "
                 + json.dumps(multi_card_id) + " && c.images?.length === 4)) && !window.hasPendingImageImports()")
        multi_card = next(card for page in state()["drawingPages"] for card in page["cards"] if card["id"] == multi_card_id)
        assert multi_card["image"] == multi_card["images"][0] == first_image, multi_card
        for path, relative in zip(multi_sources, multi_card["images"][1:]):
            assert (data_root / relative).read_bytes() == path.read_bytes(), relative
            path.unlink()
        gallery = f"document.querySelector('.drawing-card[data-id={json.dumps(multi_card_id)}] .card-image-grid')"
        wait_for(f"[...{gallery}.querySelectorAll('img')].every(i=>i.complete && i.naturalWidth>0)")
        positions = json.loads(js(f"JSON.stringify([...{gallery}.children].map(e=>{{ const r=e.getBoundingClientRect(); return [r.x,r.y,r.width,r.height]; }}))"))
        assert len(positions) == 4 and all(w > 0 and h > 0 for _, _, w, h in positions), positions
        assert len({x for x, _, _, _ in positions}) == len({y for _, y, _, _ in positions}) == 2, positions

        # Uniform page width is adjustable and persisted only on the current drawing page.
        size_slider = js("document.querySelector('#drawing-card-size')?.value")
        assert size_slider is not None, "Drawing card size slider is missing"
        js("(() => { const s=document.querySelector('#drawing-card-size'); s.value='360'; s.dispatchEvent(new Event('input',{bubbles:true})); s.dispatchEvent(new Event('change',{bubbles:true})); })()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.find(p=>p.id===" + json.dumps(drawing_id) + ").cardWidth === 360")
        dimensions = json.loads(js("JSON.stringify([...document.querySelectorAll('#drawing-cards > .drawing-card, #add-card')].map(e=>{ const r=e.getBoundingClientRect(); return [r.width,r.height,r.top]; }))"))
        assert all(abs(w - 360) < 1 and abs(h - 300) < 1 for w, h, _ in dimensions), dimensions
        assert len({top for _, _, top in dimensions}) > 1, dimensions
        assert js("document.querySelector('#drawing-card-size-value').textContent.includes('360')"), "Size output did not update"
        # At minimum width, the editable text content must clear the action buttons.
        js("(() => { const s=document.querySelector('#drawing-card-size'); s.value='180'; s.dispatchEvent(new Event('input',{bubbles:true})); s.dispatchEvent(new Event('change',{bubbles:true})); })()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.find(p=>p.id===" + json.dumps(drawing_id) + ").cardWidth === 180")
        bounds = json.loads(js("JSON.stringify((()=>{const card=document.querySelector('.drawing-card');const text=card.querySelector('.card-text');const actions=card.querySelector('.card-actions');const saved=text.textContent;text.textContent='第一行文字\\n第二行文字\\n第三行文字';const r=text.getBoundingClientRect();const result={textRight:r.right-parseFloat(getComputedStyle(text).paddingRight),actionsLeft:actions.getBoundingClientRect().left,width:card.getBoundingClientRect().width,whiteSpace:getComputedStyle(text).whiteSpace};text.textContent=saved;return result})())"))
        assert bounds["whiteSpace"] == "pre-wrap", bounds
        assert abs(bounds["width"] - 180) < 1 and bounds["textRight"] <= bounds["actionsLeft"], bounds
        js("(() => { const s=document.querySelector('#drawing-card-size'); s.value='360'; s.dispatchEvent(new Event('input',{bubbles:true})); s.dispatchEvent(new Event('change',{bubbles:true})); })()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.find(p=>p.id===" + json.dumps(drawing_id) + ").cardWidth === 360")

        # A QMimeData image without any URL must route through the same card drop path.
        raw_image_card_id = next(page for page in state()["drawingPages"] if page["id"] == drawing_id)["cards"][1]["id"]
        raw_position = json.loads(js("JSON.stringify((() => { const e=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(raw_image_card_id) + "); const r=e.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2] })())"))
        raw_mime = QMimeData()
        raw_image = QImage(4, 4, QImage.Format.Format_ARGB32)
        raw_image.fill(Qt.GlobalColor.red)
        raw_mime.setImageData(raw_image)
        raw_point = QPoint(round(raw_position[0]), round(raw_position[1]))
        raw_enter = QDragEnterEvent(raw_point, Qt.CopyAction, raw_mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window.view, raw_enter)
        assert raw_enter.isAccepted(), "Addressless QMimeData image drag-enter was not accepted"
        raw_drop = QDropEvent(QPointF(raw_point), Qt.CopyAction, raw_mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(window.view, raw_drop)
        assert raw_drop.isAccepted(), "Addressless QMimeData image drop was not accepted"
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.id === " + json.dumps(drawing_id) + " && p.cards.some(c => c.id === " + json.dumps(raw_image_card_id) + " && c.image))")
        wait_for("!window.hasPendingImageImports()")

        # Exercise the browser drop event as well, using a real File object with PNG bytes.
        b64 = __import__("base64").b64encode(png).decode("ascii")
        dom_card_id = next(page for page in state()["drawingPages"] if page["id"] == drawing_id)["cards"][0]["id"]
        js("(() => { const bytes=Uint8Array.from(atob(" + json.dumps(b64) + "), c=>c.charCodeAt(0)); const file=new File([bytes], 'drop.png', {type:'image/png'}); const transfer=new DataTransfer(); transfer.items.add(file); const card=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(dom_card_id) + "); card.dispatchEvent(new DragEvent('drop',{bubbles:true,cancelable:true,dataTransfer:transfer})); })()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.id === " + json.dumps(drawing_id) + " && p.cards.some(c => c.id === " + json.dumps(dom_card_id) + " && c.image))")
        wait_for("Boolean(document.querySelector('#drawing-cards > .drawing-card img'))")
        wait_for("!window.hasPendingImageImports()")

        # Exercise an actual QWidget HTML-reference drop, as produced by chat applications.
        js("document.querySelector('#add-card').click()")
        wait_for("document.querySelectorAll('#drawing-cards > .drawing-card[data-id]').length === 4")
        html_drop_card_id = state()["drawingPages"][-1]["cards"][-1]["id"]
        html_mime = QMimeData()
        html_url = QUrl.fromLocalFile(str(source_image.resolve())).toString()
        html_mime.setHtml('<div><img src="' + html_url + '"></div>')
        html_position = json.loads(js("JSON.stringify((() => { const e=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(html_drop_card_id) + "); const r=e.getBoundingClientRect(); return [r.x+r.width/2,r.y+r.height/2] })())"))
        html_point = QPoint(round(html_position[0]), round(html_position[1]))
        html_receiver = window.view.focusProxy()
        html_receiver_point = html_receiver.mapFrom(window.view, html_point)
        html_enter = QDragEnterEvent(html_receiver_point, Qt.CopyAction, html_mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(html_receiver, html_enter)
        assert html_enter.isAccepted(), "HTML image-reference drag-enter was not accepted"
        html_drop = QDropEvent(QPointF(html_receiver_point), Qt.CopyAction, html_mime, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(html_receiver, html_drop)
        assert html_drop.isAccepted(), "HTML image-reference drop was not accepted"
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.cards.some(c => c.id === " + json.dumps(html_drop_card_id) + " && c.image))")
        wait_for("!window.hasPendingImageImports()")

        # Context-menu paste must use the fake Qt MIME data and keep the import attached to the right-clicked card.
        js("document.querySelector('#add-card').click()")
        wait_for("document.querySelectorAll('#drawing-cards > .drawing-card[data-id]').length === 5")
        context_paste_card_id = state()["drawingPages"][-1]["cards"][-1]["id"]
        clipboard_source = data_root.parent / "剪贴板 空格 图片.png"
        clipboard_source.write_bytes(png)
        clipboard_mime = QMimeData()
        clipboard_url = QUrl.fromLocalFile(str(clipboard_source.resolve())).toString()
        clipboard_mime.setHtml('<p>clipboard reference</p><img src="' + clipboard_url + '">')
        original_clipboard_reader = window.bridge._clipboard_mime_data
        window.bridge._clipboard_mime_data = lambda: clipboard_mime
        original_page_url = window.view.url().toString()
        try:
            js("[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(context_paste_card_id) + ").dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:400,clientY:200}))")
            assert js("document.querySelector('#paste-image') && !document.querySelector('#paste-image').hidden"), "Card context menu did not expose paste-image"
            js("document.querySelector('#paste-image').click()")
            wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.cards.some(c => c.id === " + json.dumps(context_paste_card_id) + " && c.image))")
            wait_for("!window.hasPendingImageImports()")
        finally:
            window.bridge._clipboard_mime_data = original_clipboard_reader
        assert window.isVisible(), "Image paste closed the application window"
        assert window.view.url().toString() == original_page_url, "Image paste navigated away from the mindmap"
        clipboard_image = next(card for page in state()["drawingPages"] for card in page["cards"] if card["id"] == context_paste_card_id)["image"]
        # Deleting an imported card must be reversible with its complete data.
        image_card = next(c for p in state()["drawingPages"] for c in p["cards"] if c["id"] == context_paste_card_id)
        js("window.__savedConfirm=window.confirm; window.confirm=()=>true; [...document.querySelectorAll('.drawing-card')].find(c=>c.dataset.id===" + json.dumps(context_paste_card_id) + ").querySelector('.card-delete').click()")
        wait_for("!JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(context_paste_card_id) + "))")
        js("document.activeElement?.blur(); window.dispatchEvent(new KeyboardEvent('keydown',{key:'z',ctrlKey:true,bubbles:true,cancelable:true})); window.confirm=window.__savedConfirm")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(context_paste_card_id) + "))")
        restored_image_card = next(c for p in state()["drawingPages"] for c in p["cards"] if c["id"] == context_paste_card_id)
        assert restored_image_card == image_card, (restored_image_card, image_card)
        clipboard_source.unlink()
        (data_root / "drawing-context-paste.json").write_text(json.dumps({"cardId": context_paste_card_id, "image": clipboard_image}, ensure_ascii=False), encoding="utf-8")

        js("document.querySelector(\"button.page-tab[data-page-id='home']\").click()")
        wait_for("Boolean(document.querySelector('#bubble-layer'))")
        assert len(state()["nodes"]) == 2, "Switching pages changed home bubbles"
        js("[...document.querySelectorAll('.page-tab')].find(tab => tab.dataset.pageId === " + json.dumps(drawing_id) + ").click()")
        wait_for("JSON.parse(window.serializeMindMapState()).activePageId === " + json.dumps(drawing_id))

        # A second drawing page has its own initial cards, editor text, and index.
        js("document.querySelector('#add-page').click()")
        wait_for("document.querySelectorAll('#drawing-cards > .drawing-card[data-id]').length === 2")
        second_id = state()["activePageId"]
        assert second_id != drawing_id
        assert js("JSON.parse(window.serializeMindMapState()).drawingPages.find(p=>p.id===" + json.dumps(second_id) + ").cardWidth !== 360"), "Card width leaked to another page"
        js("document.querySelector('#drawing-cards > .drawing-card[data-id]').click(); document.querySelector('#thought-input').value='第二页独立内容'; document.querySelector('#composer').requestSubmit()")
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.id === " + json.dumps(second_id) + " && p.cards.some(c => c.text === '第二页独立内容'))")
        second_index = js("JSON.stringify([...document.querySelectorAll('#bubble-index-list .bubble-index-item')].map(x => x.textContent))")
        assert "第二页独立内容" in second_index and "卡片修订" not in second_index, second_index
        js("[...document.querySelectorAll('.page-tab')].find(tab => tab.dataset.pageId === " + json.dumps(drawing_id) + ").click()")
        wait_for("JSON.parse(window.serializeMindMapState()).activePageId === " + json.dumps(drawing_id))
        assert js("document.querySelector('#thought-input').value === ''"), "Switching back to the page repopulated the composer from stored text"
        assert "卡片修订" in js("JSON.stringify([...document.querySelectorAll('#bubble-index-list .bubble-index-item')].map(x => x.textContent))")
        js("[...document.querySelectorAll('.page-tab')].find(tab => tab.dataset.pageId === " + json.dumps(second_id) + ").click()")
        wait_for("JSON.parse(window.serializeMindMapState()).activePageId === " + json.dumps(second_id))

        # Home cannot be deleted; a drawing page's tab shares the delete confirmation action.
        js("document.querySelector(\"button.page-tab[data-page-id='home']\").dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:400,clientY:200}))")
        assert js("document.querySelector('#context-menu').getAttribute('aria-hidden') === 'true'"), "Home tab should not offer deletion"
        js("document.querySelector('#add-page').click()")
        wait_for("document.querySelectorAll('.page-tab').length === 4")
        doomed_page_id = state()["activePageId"]
        js("document.querySelector('.page-tab.active').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:400,clientY:200}))")
        assert js("document.querySelector('#context-menu').getAttribute('aria-hidden') === 'false'"), "Drawing page tab context menu did not open"
        assert "删除页面" in js("document.querySelector('#delete-bubble').textContent"), "Page context menu action label is incorrect"
        js("window.__oldConfirm=window.confirm; window.confirm=()=>false; document.querySelector('#delete-bubble').click()")
        assert any(p["id"] == doomed_page_id for p in state()["drawingPages"])
        js("window.confirm=()=>true; document.querySelector('.page-tab.active').dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:400,clientY:200})); document.querySelector('#delete-bubble').click()")
        wait_for("!JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.id===" + json.dumps(doomed_page_id) + ")")
        QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
        wait_for("JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.id===" + json.dumps(doomed_page_id) + ")")
        js("[...document.querySelectorAll('.page-tab')].find(t=>t.dataset.pageId===" + json.dumps(doomed_page_id) + ").dispatchEvent(new MouseEvent('contextmenu',{bubbles:true,cancelable:true,clientX:400,clientY:200}))")
        js("document.querySelector('#delete-bubble').click(); window.confirm=window.__oldConfirm")
        wait_for("!JSON.parse(window.serializeMindMapState()).drawingPages.some(p => p.id === " + json.dumps(doomed_page_id) + ")")
        retained = state()
        assert {page["id"] for page in retained["drawingPages"]} == {drawing_id, second_id}, retained["drawingPages"]
        assert len(retained["nodes"]) == 2, "Deleting a page changed home bubbles"
        assert any(card["text"] == "第二页独立内容" for card in next(p for p in retained["drawingPages"] if p["id"] == second_id)["cards"])
        assert any(card["text"] == "卡片修订" for card in next(p for p in retained["drawingPages"] if p["id"] == drawing_id)["cards"])
        js("[...document.querySelectorAll('.page-tab')].find(tab => tab.dataset.pageId === " + json.dumps(second_id) + ").click()")
        wait_for("JSON.parse(window.serializeMindMapState()).activePageId === " + json.dumps(second_id))

        # Paste from a synthetic QMimeData only; never read or change the real system clipboard.
        pending_card_id = state()["drawingPages"][-1]["cards"][1]["id"]
        js("[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(pending_card_id) + ").click()")
        paste_mime = QMimeData()
        paste_image = QImage(4, 4, QImage.Format.Format_ARGB32)
        paste_image.fill(Qt.GlobalColor.blue)
        paste_mime.setImageData(paste_image)
        original_clipboard_reader = window.view._clipboard_mime_data
        window.view._clipboard_mime_data = lambda: paste_mime
        try:
            QTest.keyClick(window.view.focusProxy(), Qt.Key.Key_V, Qt.KeyboardModifier.ControlModifier)
        finally:
            window.view._clipboard_mime_data = original_clipboard_reader
        assert js("window.hasPendingImageImports() || JSON.parse(window.serializeMindMapState()).drawingPages.some(p=>p.cards.some(c=>c.id===" + json.dumps(pending_card_id) + " && c.image))"), "Paste must start an import or finish saving the image before closing"

        # Retain the image created through the native sourcePath bridge and the two UI drop paths.
        current = state()
        assert current["activePageId"] == second_id
        active = next(page for page in current["drawingPages"] if page["id"] == drawing_id)
        assert len(active["cards"]) == 5, active
        assert any(card.get("image") for page in current["drawingPages"] for card in page["cards"]), current
        (data_root / "drawing-expected.json").write_text(json.dumps(current, ensure_ascii=False), encoding="utf-8")
        (data_root / "drawing-image-path.txt").write_text(import_result["image"], encoding="utf-8")
    elif phase in ("drawing-restart", "updated-drawing-restart"):
        expected = json.loads((data_root / "drawing-expected.json").read_text(encoding="utf-8"))
        actual = state()
        for key in ("nodes", "camera", "selectedId", "draft", "theme", "drawingPages", "activePageId"):
            assert actual.get(key) == expected.get(key), (key, actual.get(key), expected.get(key))
        assert any(page["name"] == "复核图页" for page in actual["drawingPages"]), actual["drawingPages"]
        assert len(actual["drawingPages"]) == 2, actual["drawingPages"]
        assert any(card["text"] == "卡片修订" for page in actual["drawingPages"] for card in page["cards"]), actual["drawingPages"]
        assert any(card["text"] == "第二页独立内容" for page in actual["drawingPages"] for card in page["cards"]), actual["drawingPages"]
        assert any("www.example.com" in card.get("link", "") for page in actual["drawingPages"] for card in page["cards"]), actual["drawingPages"]
        image_rel = (data_root / "drawing-image-path.txt").read_text(encoding="utf-8")
        imported = data_root / image_rel.replace("/", os.sep)
        assert imported.is_file(), imported
        # Imported image should render after the original source is gone and a fresh profile is created.
        source_image = data_root.parent / "drawing-source.png"
        source_image.unlink(missing_ok=True)
        wait_for("Boolean(document.querySelector('#drawing-cards > .drawing-card img')?.complete && document.querySelector('#drawing-cards > .drawing-card img').naturalWidth > 0)")
        rendered_src = js("document.querySelector('#drawing-cards > .drawing-card img').currentSrc")
        assert rendered_src.startswith("file:"), rendered_src
        clipboard_expected = json.loads((data_root / "drawing-context-paste.json").read_text(encoding="utf-8"))
        clipboard_card = next(card for page in actual["drawingPages"] for card in page["cards"] if card["id"] == clipboard_expected["cardId"])
        assert clipboard_card["image"] == clipboard_expected["image"], clipboard_card
        clipboard_page = next(page for page in actual["drawingPages"] if any(card["id"] == clipboard_expected["cardId"] for card in page["cards"]))
        js("[...document.querySelectorAll('.page-tab')].find(tab=>tab.dataset.pageId===" + json.dumps(clipboard_page["id"]) + ").click()")
        wait_for("JSON.parse(window.serializeMindMapState()).activePageId === " + json.dumps(clipboard_page["id"]))
        assert js("document.querySelector('#drawing-card-size').valueAsNumber === 360")
        multi_card = next(card for card in clipboard_page["cards"] if len(card.get("images", [])) == 4)
        gallery = f"document.querySelector('.drawing-card[data-id={json.dumps(multi_card['id'])}] .card-image-grid')"
        wait_for(f"{gallery}?.children.length === 4 && [...{gallery}.querySelectorAll('img')].every(i=>i.complete && i.naturalWidth>0)")
        wait_for("(() => { const card=[...document.querySelectorAll('#drawing-cards > .drawing-card[data-id]')].find(x=>x.dataset.id===" + json.dumps(clipboard_expected["cardId"]) + "); const image=card?.querySelector('img'); return Boolean(image?.complete && image.naturalWidth>0) })()")
        js("[...document.querySelectorAll('.page-tab')].find(tab=>tab.dataset.pageId===" + json.dumps(actual["activePageId"]) + ").click()")
        assert len(actual["nodes"]) == 2
    window.close()
    deadline = time.monotonic() + 15
    while window.isVisible() and time.monotonic() < deadline:
        QTest.qWait(20)
    assert not window.isVisible(), "Close did not finish"
    if phase == "create":
        saved = json.loads((data_root / "mindmap.json").read_text(encoding="utf-8"))
        (data_root / "close-save.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
        assert saved["draft"] == "最后关闭草稿"
    if phase == "drawing-create":
        saved = json.loads((data_root / "mindmap.json").read_text(encoding="utf-8"))
        pending_page = next(page for page in saved["drawingPages"] for card in page["cards"] if card["id"] == pending_card_id)
        pending_card = next(card for card in pending_page["cards"] if card["id"] == pending_card_id)
        assert pending_card.get("image"), "Close returned before saving the pending dropped image"
        assert not window.isVisible(), "Close did not finish after pending image import"
        # The next process also opens a card using only the original single-image field.
        clipboard_card = next(card for page in saved["drawingPages"] for card in page["cards"]
                              if card["id"] == context_paste_card_id)
        assert clipboard_card.pop("images") == [clipboard_card["image"]], clipboard_card
        assert window.store.save(json.dumps(saved, ensure_ascii=False))["ok"]
        (data_root / "drawing-expected.json").write_text(json.dumps(saved, ensure_ascii=False), encoding="utf-8")
    # Dispose the page before its explicit profile.
    window.view.page().deleteLater()
    QTest.qWait(100)
    window.profile.deleteLater()
    QTest.qWait(100)


def run():
    temporary = Path(tempfile.mkdtemp(prefix="fuxiang-smoke-"))
    try:
        data_root = temporary / "data"
        from updater import RELEASE_FILES, check_for_update, select_runtime, release_source
        install = temporary / "install"
        source_copy = temporary / "release-source"
        cache = temporary / "update-cache"
        for directory in (install, source_copy):
            directory.mkdir()
            for name in RELEASE_FILES:
                shutil.copy2(ROOT / release_source(name), directory / (release_source(name) if directory == source_copy else name))
            (directory / "update_config.json").write_text(
                json.dumps({"repository": "staryx123/FuxiangMindMap"}), encoding="utf-8")
        old_version = (install / "VERSION").read_text(encoding="utf-8").strip()
        major, minor, patch_number = map(int, old_version.split("."))
        new_version = f"{major}.{minor}.{patch_number + 1}"
        (source_copy / "VERSION").write_text(new_version, encoding="utf-8")
        (source_copy / "tools").mkdir()
        shutil.copy2(ROOT / "tools" / "build_release.py", source_copy / "tools")
        subprocess.run(
            [sys.executable, str(source_copy / "tools" / "build_release.py"),
             "--output-dir", str(temporary / "release"),
             "--repository", "staryx123/FuxiangMindMap"], check=True, capture_output=True)
        archive = (temporary / "release" / f"FuxiangMindMap-{new_version}.zip").read_bytes()
        tag = "v" + new_version
        asset = {
            "name": f"FuxiangMindMap-{new_version}.zip", "state": "uploaded",
            "size": len(archive), "digest": "sha256:" + hashlib.sha256(archive).hexdigest(),
            "browser_download_url": (
                f"https://github.com/staryx123/FuxiangMindMap/releases/download/{tag}/"
                f"FuxiangMindMap-{new_version}.zip"),
        }

        def fetch(url, limit):
            if url == "https://api.github.com/repos/staryx123/FuxiangMindMap/releases/latest":
                return json.dumps({"tag_name": tag, "assets": [asset],
                                   "draft": False, "prerelease": False}).encode()
            if url == asset["browser_download_url"]:
                return archive
            raise AssertionError(url)

        runtime = None
        for phase in ("create", "restart", "moved", "interactions", "drawing-create",
                      "drawing-restart", "updated-drawing-restart", "seed-legacy", "migrate"):
            if phase == "moved":
                assert check_for_update(install, cache, fetch=fetch) == new_version
                runtime = select_runtime(install, cache)
                assert runtime != install
                assert (runtime / "VERSION").read_text(encoding="utf-8").strip() == new_version
            active_root = temporary / "legacy" if phase in ("seed-legacy", "migrate") else data_root
            result = subprocess.run([sys.executable, str(Path(__file__).resolve()), phase, str(active_root),
                                     str(runtime if phase in ("moved", "updated-drawing-restart") else ROOT)],
                                    capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", timeout=60,
                                    env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
            if result.returncode:
                details = ""
                if phase == "restart" and (data_root / "close-snapshot.json").exists():
                    snapshot = json.loads((data_root / "close-snapshot.json").read_text(encoding="utf-8"))
                    close_save = json.loads((data_root / "close-save.json").read_text(encoding="utf-8"))
                    details = f"\nselectedId diagnostic: before close={snapshot.get('selectedId')!r}, native save={close_save.get('selectedId')!r}"
                raise RuntimeError(phase + details + ": " + (result.stdout + result.stderr)[-5000:])
            print("PASS", phase, flush=True)
            if phase == "drawing-create":
                (temporary / "drawing-source.png").unlink(missing_ok=True)
            if phase == "seed-legacy":
                # Only remove the known files in this test's temporary directory.
                for name in ("mindmap.json", "mindmap.backup.json"):
                    (active_root / name).unlink(missing_ok=True)
    except Exception:
        print("Preserved temporary verification data:", temporary, flush=True)
        raise
    else:
        shutil.rmtree(temporary)


if __name__ == "__main__":
    if len(sys.argv) == 4:
        worker(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
    else:
        run()
