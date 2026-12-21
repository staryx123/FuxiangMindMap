(() => {
  "use strict";

  const STORAGE_KEY = "fuxiang-mindmap-v1";
  const BACKUP_KEY = `${STORAGE_KEY}-backup`;
  const $ = (selector) => document.querySelector(selector);
  const viewport = $("#viewport");
  const world = $("#world");
  const layer = $("#bubble-layer");
  const svg = $("#connections");
  const input = $("#thought-input");
  const emptyState = $("#empty-state");
  const parentHint = $("#parent-hint");
  const selectionDot = $("#selection-dot");
  const zoomLabel = $("#zoom-label");
  const contextMenu = $("#context-menu");
  const indexPanel = $("#bubble-index");
  const indexList = $("#bubble-index-list");
  const searchInput = $("#bubble-search-input");
  const wallpaperLayers = [$(".wallpaper-a"), $(".wallpaper-b")];
  const themeToggle = $("#theme-toggle");
  const saveStatus = $("#save-status");
  const pageTabs = $("#page-tabs");
  const drawingBoard = $("#drawing-board");
  const drawingCards = $("#drawing-cards");
  const addCardButton = $("#add-card");
  const cardSize = $("#drawing-card-size");
  const cardSizeValue = $("#drawing-card-size-value");
  const defaultCardWidth = 240;
  const imageUrls = new Map();
  const pendingImages = new Map();
  const imageImportRequests = new Map();
  const deletedItems = [];
  const connections = new Map();
  const imageObserver = new IntersectionObserver((entries) => {
    for (const entry of entries) {
      if (!entry.isIntersecting) continue;
      const image = entry.target;
      imageObserver.unobserve(image);
      if (image.isConnected) loadCardImage(image);
    }
  }, { root: drawingBoard, rootMargin: "240px 0px" });

  let state = { nodes: [] };
  let storageBridge = null;
  let ready = false;
  let saveTimer = 0;
  let saveRevision = 0;
  let recoveryNotice = "";
  let selectedId = null;
  let camera = { x: 0, y: 0, scale: 1 };
  let interaction = null;
  let animationFrame = 0;
  let physicsFrame = 0;
  let lastPhysicsTime = 0;
  let contextNodeId = null;
  let contextKind = "bubble";
  let contextPageId = null;
  let editingCard = null;
  let editingLink = null;
  let focusedRevealId = null;
  let galleryImages = [];
  let galleryIndex = -1;
  let activeWallpaperLayer = 0;
  let galleryTimer = 0;
  const elements = new Map();
  const motion = new Map();
  $("#app").inert = true;

  function shuffle(items) {
    const result = [...items];
    for (let index = result.length - 1; index > 0; index -= 1) {
      const target = Math.floor(Math.random() * (index + 1));
      [result[index], result[target]] = [result[target], result[index]];
    }
    return result;
  }

  function showNextWallpaper() {
    if (!galleryImages.length || state.theme === "monochrome") return;
    galleryIndex = (galleryIndex + 1) % galleryImages.length;
    const nextLayerIndex = activeWallpaperLayer === 0 ? 1 : 0;
    const nextLayer = wallpaperLayers[nextLayerIndex];
    const currentLayer = wallpaperLayers[activeWallpaperLayer];
    const safeUrl = galleryImages[galleryIndex].replace(/"/g, "%22");
    nextLayer.style.backgroundImage = `url("${safeUrl}")`;
    nextLayer.classList.add("active");
    currentLayer.classList.remove("active");
    activeWallpaperLayer = nextLayerIndex;
  }

  window.setGalleryImages = (images) => {
    window.clearInterval(galleryTimer);
    galleryImages = shuffle(Array.isArray(images) ? images : []);
    document.querySelector("#app").classList.toggle("has-wallpaper", galleryImages.length > 0);
    galleryIndex = -1;
    if (!galleryImages.length) {
      wallpaperLayers.forEach((layer) => {
        layer.classList.remove("active");
        layer.style.backgroundImage = "";
      });
      return;
    }
    showNextWallpaper();
    if (galleryImages.length > 1 && state.theme !== "monochrome") galleryTimer = window.setInterval(showNextWallpaper, 30000);
  };

  function isOwnedImagePath(path) {
    return typeof path === "string" && !path.includes("..")
      && /^images\/[A-Za-z0-9_-][A-Za-z0-9._-]*\.[A-Za-z0-9]{1,10}$/.test(path);
  }

  function normalizeState(saved) {
    if (!saved || !Array.isArray(saved.nodes)) throw new Error("存档缺少气泡列表");
    if (!Number.isInteger(saved.schemaVersion ?? 1) || (saved.schemaVersion ?? 1) < 1) throw new Error("存档版本无效");
    if ((saved.schemaVersion ?? 1) > 1) throw new Error("存档来自较新版本，请使用新版程序打开");
    const ids = new Set();
    const fallbackStart = Date.now() - saved.nodes.length * 60000;
    saved.nodes.forEach((node, index) => {
      if (!node || typeof node.id !== "string" || !node.id || ids.has(node.id) || typeof node.text !== "string"
          || ![node.x, node.y, node.size, node.hue].every(Number.isFinite) || node.size <= 0) {
        throw new Error("存档中的气泡数据无效，已保留原文件");
      }
      ids.add(node.id);
      if (!Number.isFinite(node.createdAt)) node.createdAt = fallbackStart + index * 60000;
    });
    if (saved.nodes.some((node) => node.parentId != null && (!ids.has(node.parentId) || node.parentId === node.id))) {
      throw new Error("存档中的分支关系无效，已保留原文件");
    }
    saved.theme = saved.theme === "monochrome" ? "monochrome" : "classic";
    saved.drawingPages ??= [];
    if (!Array.isArray(saved.drawingPages)) throw new Error("画图页面列表无效");
    const pageIds = new Set(["home"]);
    const cardIds = new Set();
    saved.drawingPages.forEach((page) => {
      if (!page || typeof page.id !== "string" || !page.id || pageIds.has(page.id)
          || typeof page.name !== "string" || !Number.isFinite(page.createdAt) || !Array.isArray(page.cards)
          || (Object.hasOwn(page, "cardWidth") && (!Number.isInteger(page.cardWidth)
            || page.cardWidth < Number(cardSize.min) || page.cardWidth > Number(cardSize.max)))) {
        throw new Error("画图页面数据无效，已保留原存档");
      }
      pageIds.add(page.id);
      page.cards.forEach((card) => {
        if (!card || typeof card.id !== "string" || !card.id || cardIds.has(card.id)
            || typeof card.text !== "string" || !Number.isFinite(card.createdAt)
            || (Object.hasOwn(card, "link") && typeof card.link !== "string")
            || (card.image != null && !isOwnedImagePath(card.image))
            || (Object.hasOwn(card, "images") && (!Array.isArray(card.images) || !card.images.every(isOwnedImagePath)))) {
          throw new Error("画图卡片数据无效，已保留原存档");
        }
        cardIds.add(card.id);
      });
      if (page.selectedCardId != null && !page.cards.some((card) => card.id === page.selectedCardId)) {
        throw new Error("选中的画图卡片无效");
      }
      // Older builds mirrored the submitted text into the composer draft.
      const selectedCard = page.cards.find((card) => card.id === page.selectedCardId);
      if (selectedCard?.text && page.draft === selectedCard.text) page.draft = "";
    });
    if ([...cardIds].some((id) => pageIds.has(id))) throw new Error("画图页面和卡片编号重复");
    saved.activePageId ??= "home";
    if (!pageIds.has(saved.activePageId)) throw new Error("当前画图页面不存在");
    saved.schemaVersion = 1;
    return saved;
  }

  function loadCachedState() {
    let failure = null;
    for (const key of [STORAGE_KEY, BACKUP_KEY]) {
      const payload = localStorage.getItem(key);
      if (!payload) continue;
      try { return normalizeState(JSON.parse(payload)); }
      catch (error) {
        if (/较新版本/.test(error.message)) throw error;
        failure = error;
      }
    }
    if (failure) throw failure;
    return { nodes: [], theme: "classic", schemaVersion: 1 };
  }

  function setSaveStatus(message, error = false, detail = "") {
    saveStatus.textContent = message;
    saveStatus.classList.toggle("save-error", error);
    saveStatus.title = detail || message;
  }

  function serializeState() {
    if (!ready) return null;
    captureEditor();
    return JSON.stringify({ ...state, schemaVersion: 1, camera, selectedId });
  }
  window.serializeMindMapState = serializeState;
  window.hasPendingImageImports = () => pendingImages.size > 0;

  function cacheState(payload) {
    const previous = localStorage.getItem(STORAGE_KEY);
    if (previous && previous !== payload) {
      try {
        normalizeState(JSON.parse(previous));
        localStorage.setItem(BACKUP_KEY, previous);
      } catch (_) { /* Keep a valid backup when the old cache is damaged. */ }
    }
    localStorage.setItem(STORAGE_KEY, payload);
  }

  function saveState(importError) {
    window.clearTimeout(saveTimer);
    const payload = serializeState();
    if (!payload) return;
    const revision = ++saveRevision;
    const notice = typeof importError === "string" ? importError : "";
    setSaveStatus("保存中…");
    if (storageBridge) {
      storageBridge.saveState(payload, (response) => {
        const result = JSON.parse(response);
        if (result.ok) {
          try { cacheState(payload); } catch (_) { /* The native file is authoritative. */ }
        }
        if (revision === saveRevision) {
          setSaveStatus(result.ok ? (notice || recoveryNotice || "已保存") : "保存失败",
            !result.ok || Boolean(notice), result.error || notice || result.path);
        }
      });
    } else {
      try {
        cacheState(payload);
        setSaveStatus("已保存");
      } catch (error) {
        setSaveStatus("保存失败", true, error.message);
      }
    }
  }

  function queueSave() {
    if (!ready) return;
    saveRevision += 1;
    recoveryNotice = "";
    window.clearTimeout(saveTimer);
    setSaveStatus("待保存");
    saveTimer = window.setTimeout(saveState, 350);
  }

  function applyTheme() {
    const monochrome = state.theme === "monochrome";
    document.body.classList.toggle("monochrome", monochrome);
    themeToggle.textContent = monochrome ? "切换原风格" : "切换黑白";
    themeToggle.title = monochrome ? "切换原有玻璃风格" : "切换纯黑白风格";
    themeToggle.setAttribute("aria-pressed", String(monochrome));
    document.querySelector('meta[name="theme-color"]').content = monochrome ? "#ffffff" : "#0b1024";
    window.clearInterval(galleryTimer);
    if (monochrome) {
      cancelAnimationFrame(physicsFrame);
      physicsFrame = 0;
      motion.clear();
      layer.classList.remove("physics-active");
    } else if (galleryImages.length) {
      showNextWallpaper();
      if (galleryImages.length > 1) galleryTimer = window.setInterval(showNextWallpaper, 30000);
    }
  }

  async function initialize() {
    try {
      let loaded;
      let recovered = false;
      if (window.qt?.webChannelTransport) {
        if (!window.QWebChannel) throw new Error("保存通道未加载，请重新打开程序");
        const channel = await new Promise((resolve) => new QWebChannel(window.qt.webChannelTransport, resolve));
        storageBridge = channel.objects.mindMapStorage;
        if (storageBridge.imageImported?.connect) {
          storageBridge.imageImported.connect((requestId, response) => {
            const pending = imageImportRequests.get(String(requestId));
            if (!pending) return;
            window.clearTimeout(pending.timer);
            imageImportRequests.delete(String(requestId));
            pending.resolve(response);
          });
        }
        const response = await new Promise((resolve) => storageBridge.loadState(resolve));
        const result = JSON.parse(response);
        if (!result.ok) throw new Error(result.error);
        loaded = result.state ? normalizeState(result.state) : loadCachedState();
        recovered = result.recovered;
        saveStatus.title = result.path;
      } else {
        loaded = loadCachedState();
      }
      state = loaded;
      state.drawingPages ??= [];
      state.activePageId ??= "home";
      selectedId = state.nodes.some((node) => node.id === state.selectedId) ? state.selectedId : null;
      if (state.camera && [state.camera.x, state.camera.y, state.camera.scale].every(Number.isFinite) && state.camera.scale > 0) {
        camera = { ...state.camera, scale: clamp(state.camera.scale, .42, 2.2) };
      }
      input.value = typeof state.draft === "string" ? state.draft : "";
      applyTheme();
      renderAll(false);
      renderPage();
      ready = true;
      $("#app").inert = false;
      input.focus();
      recoveryNotice = recovered ? "已从备份恢复" : "";
      saveState(); // Migrate the existing browser data on the first successful load.
    } catch (error) {
      setSaveStatus("读取失败", true, error.message);
      saveStatus.textContent = "读取失败：" + error.message;
      $(".footer-actions").inert = false;
      $("#app").inert = false;
      [viewport, drawingBoard, $(".page-navigation"), $("#composer"), indexPanel].forEach((element) => { element.inert = true; });
      themeToggle.disabled = true;
      $("#save-map").disabled = true;
    }
  }

  function uid() {
    return `${Date.now().toString(36)}-${Math.random().toString(36).slice(2, 8)}`;
  }

  function clamp(value, min, max) { return Math.max(min, Math.min(max, value)); }

  function currentDrawingPage() {
    return state.drawingPages?.find((page) => page.id === state.activePageId) || null;
  }

  function captureEditor() {
    flushInlineEdit();
    flushLinkEdit();
    const page = currentDrawingPage();
    if (page) {
      page.draft = input.value;
    } else {
      state.draft = input.value;
    }
  }

  function renderNavigation() {
    pageTabs.replaceChildren();
    [{ id: "home", name: "主屏幕" }, ...state.drawingPages].forEach((page) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "page-tab";
      button.dataset.pageId = page.id;
      button.textContent = page.name;
      button.setAttribute("role", "tab");
      button.setAttribute("aria-selected", String(page.id === state.activePageId));
      button.classList.toggle("active", page.id === state.activePageId);
      button.title = page.id === "home" ? "返回主屏幕" : `${page.name}（双击重命名）`;
      button.addEventListener("click", () => switchPage(page.id));
      button.addEventListener("contextmenu", (event) => {
        if (page.id === "home") { event.preventDefault(); closeContextMenu(); }
        else openDeleteMenu(event, "page", page.id);
      });
      if (page.id !== "home") button.addEventListener("dblclick", () => {
        const name = window.prompt("页面名称", page.name);
        if (name?.trim()) {
          page.name = name.trim().slice(0, 60);
          renderNavigation();
          saveState();
        }
      });
      pageTabs.appendChild(button);
    });
  }

  function renderPage() {
    finishLinkEdit();
    const page = currentDrawingPage();
    document.body.classList.toggle("drawing-page", Boolean(page));
    drawingBoard.hidden = !page;
    input.maxLength = page ? 2000 : 120;
    searchInput.placeholder = page ? "查找框内文字…" : "查找气泡…";
    indexPanel.setAttribute("aria-label", page ? "图文框时间列表" : "气泡时间列表");
    $("#send").title = page ? "记录到选中的框（Enter）" : "创建气泡";
    $("#send").setAttribute("aria-label", page ? "记录到选中的框" : "创建气泡");
    if (page) {
      applyCardWidth(page);
      input.value = typeof page.draft === "string" ? page.draft : "";
      updateCardEditor();
      renderDrawingCards();
      drawingBoard.scrollTop = page.scrollTop || 0;
    } else {
      imageObserver.disconnect();
      drawingCards.replaceChildren();
      input.value = typeof state.draft === "string" ? state.draft : "";
      updateHomeEditor();
    }
    updateComposerRows();
    renderNavigation();
    renderIndex();
    applyCamera();
  }

  function switchPage(id) {
    if (!ready || state.activePageId === id) return;
    finishInlineEdit();
    captureEditor();
    cancelAnimationFrame(physicsFrame);
    physicsFrame = 0;
    motion.clear();
    layer.classList.remove("physics-active");
    interaction = null;
    viewport.classList.remove("panning", "dragging");
    closeContextMenu();
    state.activePageId = id;
    searchInput.value = "";
    renderPage();
    input.focus();
    saveState();
  }

  function makeCard() { return { id: `card-${uid()}`, text: "", image: null, createdAt: Date.now() }; }

  function applyCardWidth(page) {
    const width = page.cardWidth ?? defaultCardWidth;
    cardSize.value = width;
    cardSizeValue.value = `${width} px`;
    drawingCards.style.setProperty("--drawing-card-width", `${width}px`);
  }

  cardSize.addEventListener("input", () => {
    const page = currentDrawingPage();
    if (!ready || !page) return;
    page.cardWidth = cardSize.valueAsNumber;
    applyCardWidth(page);
    queueSave();
  });
  cardSize.addEventListener("change", () => saveState());

  $("#add-page").addEventListener("click", () => {
    if (!ready) return;
    const cards = [makeCard(), makeCard()];
    const page = { id: `page-${uid()}`, name: "画图思想", createdAt: Date.now(), cards, selectedCardId: cards[0].id, draft: "" };
    state.drawingPages.push(page);
    switchPage(page.id);
    pageTabs.lastElementChild?.scrollIntoView({ block: "nearest", inline: "nearest" });
  });

  addCardButton.addEventListener("click", () => {
    const page = currentDrawingPage();
    if (!page || !ready) return;
    captureEditor();
    const card = makeCard();
    page.cards.push(card);
    drawingCards.insertBefore(createDrawingCard(page, card), addCardButton);
    renderIndex();
    selectCard(card.id, true);
    saveState();
  });

  function updateCardEditor() {
    const page = currentDrawingPage();
    const card = page?.cards.find((item) => item.id === page.selectedCardId);
    selectionDot.classList.toggle("visible", Boolean(card));
    parentHint.textContent = card ? "记录到选中的框" : "请先选择一个框";
    input.placeholder = card ? "输入这个框的文字，按 Enter 保存…" : "先点击一个框，再输入文字…";
  }

  function selectCard(id, scroll = false, focusComposer = true) {
    const page = currentDrawingPage();
    const card = page?.cards.find((item) => item.id === id);
    if (!card) return;
    if (page.selectedCardId !== id) {
      finishInlineEdit();
      captureEditor();
      page.selectedCardId = id;
    }
    const before = drawingCards.querySelector(".drawing-card.selected");
    const after = drawingCards.querySelector('[data-id="' + CSS.escape(id) + '"]');
    if (before !== after) {
      before?.classList.remove("selected");
      before?.setAttribute("aria-pressed", "false");
      after?.classList.add("selected");
      after?.setAttribute("aria-pressed", "true");
    }
    updateCardEditor();
    updateIndexSelection();
    if (scroll) after?.scrollIntoView({ behavior: state.theme === "monochrome" ? "auto" : "smooth", block: "nearest" });
    if (focusComposer) input.focus();
    queueSave();
  }

  function flushInlineEdit() {
    if (!editingCard) return;
    const { page, card, element } = editingCard;
    if (state.drawingPages.includes(page) && page.cards.includes(card)) card.text = element.innerText;
  }

  function finishInlineEdit() {
    if (!editingCard) return;
    flushInlineEdit();
    const { element, card } = editingCard;
    editingCard = null;
    element.contentEditable = "false";
    updateCardIndex(card);
    queueSave();
  }

  function startInlineEdit(page, card, element) {
    finishLinkEdit();
    finishInlineEdit();
    selectCard(card.id, false, false);
    editingCard = { page, card, element };
    element.contentEditable = "true";
    element.focus();
    const range = document.createRange();
    range.selectNodeContents(element);
    range.collapse(false);
    const selection = window.getSelection();
    selection.removeAllRanges();
    selection.addRange(range);
  }

  function rememberDeletion(item) {
    // Only retain the deleted object and its position, never the image bytes or whole document.
    deletedItems.push(structuredClone(item));
    if (deletedItems.length > 50) deletedItems.shift();
  }

  function deleteDrawingCard(pageId, cardId) {
    const page = state.drawingPages.find((item) => item.id === pageId);
    const index = page?.cards.findIndex((card) => card.id === cardId);
    if (!page || index < 0) return;
    closeContextMenu();
    if (!window.confirm("是否删除这个图文框及其中的图片、文字和链接？")) return;
    finishInlineEdit();
    finishLinkEdit();
    captureEditor();
    rememberDeletion({ pageId, index, card: page.cards[index] });
    page.cards.splice(index, 1);
    if (page.selectedCardId === cardId) page.selectedCardId = null;
    if (state.activePageId === pageId) {
      const removed = drawingCards.querySelector(`[data-id="${CSS.escape(cardId)}"]`);
      removed?.querySelectorAll("img").forEach((image) => imageObserver.unobserve(image));
      removed?.remove();
      updateCardEditor();
      renderIndex();
    }
    document.activeElement?.blur();
    saveState();
  }

  function deleteDrawingPage(pageId) {
    const index = state.drawingPages.findIndex((page) => page.id === pageId);
    if (index < 0) return;
    const page = state.drawingPages[index];
    closeContextMenu();
    if (!window.confirm(`是否删除页面「${page.name}」及其中的所有图文框？`)) return;
    finishInlineEdit();
    finishLinkEdit();
    captureEditor();
    rememberDeletion({ page, index });
    state.drawingPages.splice(index, 1);
    if (state.activePageId === pageId) state.activePageId = "home";
    renderPage();
    document.activeElement?.blur();
    saveState();
  }

  function undoDeletion() {
    const item = deletedItems.at(-1);
    if (!item) return;
    finishInlineEdit();
    finishLinkEdit();
    captureEditor();
    closeContextMenu();
    if (item.node) {
      deletedItems.pop();
      if (currentDrawingPage()) switchPage("home");
      state.nodes.splice(item.index, 0, item.node);
      const children = new Set(item.children);
      for (const node of state.nodes) {
        if (children.has(node.id)) node.parentId = item.node.id;
      }
      selectedId = item.node.id;
      renderAll();
      updateHomeEditor();
      document.activeElement?.blur();
      saveState();
      return;
    }
    const page = item.page || state.drawingPages.find((p) => p.id === item.pageId);
    if (!page) return;
    deletedItems.pop();
    if (item.page) state.drawingPages.splice(item.index, 0, page);
    else {
      page.cards.splice(item.index, 0, item.card);
      page.selectedCardId = item.card.id;
    }
    if (state.activePageId !== page.id) switchPage(page.id);
    else renderPage();
    document.activeElement?.blur();
    if (item.card) {
      const restored = drawingCards.querySelector(`[data-id="${CSS.escape(item.card.id)}"]`);
      restored?.scrollIntoView({ block: "nearest" });
      restored?.focus({ preventScroll: true });
    }
    saveState();
  }

  function normalizeWebLink(value) {
    if (/[\u0000-\u001f\u007f-\u009f]/.test(value)) return null;
    value = value.trim();
    if (!value || /[\s\\]/u.test(value) || value.startsWith("//")) return null;
    const explicit = /^https?:\/\//i.test(value);
    if (!explicit && /^[a-z][a-z0-9+.-]*:/i.test(value)) return null;
    const candidate = explicit ? value : `https://${value}`;
    try {
      // URL() repairs some malformed hosts; reject missing hosts before parsing.
      const authority = candidate.match(/^https?:\/\/([^/?#]+)/i)?.[1];
      if (!authority || authority.includes("@") || authority.endsWith(":")) return null;
      const url = new URL(candidate);
      if (!url.hostname || (url.port && Number(url.port) < 1)) return null;
      const host = url.hostname.replace(/\.$/, "");
      if (host !== "localhost" && !host.startsWith("[") && !/^\d+(?:\.\d+){3}$/.test(host)) {
        const labels = host.split(".");
        if (host.length > 253 || labels.length < 2 || !/[a-z]/i.test(labels.at(-1))
            || labels.some((label) => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/i.test(label))) return null;
      }
      return url.href;
    } catch (_) { return null; }
  }

  function flushLinkEdit() {
    if (!editingLink) return;
    const { page, card, editor } = editingLink;
    if (state.drawingPages.includes(page) && page.cards.includes(card)) card.link = editor.value;
  }

  function finishLinkEdit() {
    if (!editingLink) return;
    flushLinkEdit();
    const { page, card, element } = editingLink;
    editingLink = null;
    if (!state.drawingPages.includes(page) || !page.cards.includes(card)) return;
    card.link = card.link.trim();
    if (!card.link) delete card.link;
    if (element.isConnected) renderCardLink(page, card, element);
    queueSave();
  }

  function cardAction(className, label) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = className;
    const caption = document.createElement("span");
    caption.textContent = label;
    const plus = document.createElement("span");
    plus.className = "card-action-plus";
    plus.setAttribute("aria-hidden", "true");
    plus.textContent = "+";
    button.append(caption, plus);
    return button;
  }

  function renderCardLink(page, card, element, editing = false) {
    element.querySelectorAll(".card-link-add, .card-link-row").forEach((item) => item.remove());
    element.classList.toggle("has-link", Boolean(card.link?.trim()) || editing);
    if (!card.link?.trim() && !editing) {
      const add = cardAction("card-link-add", "添加链接");
      add.addEventListener("click", (event) => {
        event.stopPropagation();
        finishInlineEdit();
        finishLinkEdit();
        selectCard(card.id, false, false);
        renderCardLink(page, card, element, true);
      });
      element.querySelector(".card-actions").prepend(add);
      return;
    }
    const row = document.createElement("div");
    row.className = "card-link-row";
    row.addEventListener("click", (event) => event.stopPropagation());
    row.addEventListener("contextmenu", (event) => event.stopPropagation());
    if (editing) {
      const editor = document.createElement("input");
      editor.type = "text";
      editor.className = "card-link-input";
      editor.setAttribute("aria-label", "框的网页链接");
      editor.autocomplete = "off";
      editor.spellcheck = false;
      editor.value = card.link || "";
      editingLink = { page, card, element, editor };
      editor.addEventListener("input", () => { flushLinkEdit(); queueSave(); });
      editor.addEventListener("paste", (event) => event.stopPropagation());
      editor.addEventListener("blur", () => { if (editingLink?.editor === editor) finishLinkEdit(); });
      editor.addEventListener("keydown", (event) => {
        if (!event.isComposing && (event.key === "Enter" || event.key === "Escape")) {
          event.preventDefault();
          event.stopPropagation();
          finishLinkEdit();
          saveState();
        }
      });
      row.appendChild(editor);
      element.appendChild(row);
      editor.focus();
      return;
    }
    const url = normalizeWebLink(card.link);
    const link = document.createElement(url ? "a" : "span");
    link.className = `card-link${url ? "" : " invalid"}`;
    link.textContent = card.link;
    link.title = url || "不是有效的网页链接";
    if (url) {
      link.href = url;
      link.draggable = false;
      link.addEventListener("click", (event) => {
        event.preventDefault();
        event.stopPropagation();
        if (storageBridge?.openWebLink) {
          storageBridge.openWebLink(url, (opened) => {
            if (!opened) setSaveStatus("无法打开网页，请检查网址和默认浏览器", true);
          });
        } else window.open(url, "_blank", "noopener,noreferrer");
      });
    }
    const remove = document.createElement("button");
    remove.type = "button";
    remove.className = "card-link-remove";
    remove.textContent = "−";
    remove.title = "删除链接";
    remove.setAttribute("aria-label", "删除链接");
    remove.addEventListener("click", (event) => {
      event.stopPropagation();
      delete card.link;
      renderCardLink(page, card, element);
      saveState();
    });
    row.append(link, remove);
    element.appendChild(row);
  }

  function cardImagePaths(card) {
    const paths = card.images ?? [];
    // Older saves store only image. Keep that image even if the list is absent.
    return card.image && !paths.includes(card.image) ? [card.image, ...paths] : paths;
  }

  async function loadCardImage(image) {
    const path = image.dataset.path;
    if (!imageUrls.has(path) && storageBridge?.resourceUrl) {
      const request = new Promise((resolve) => storageBridge.resourceUrl(path, resolve));
      imageUrls.set(path, request);
    }
    const url = await imageUrls.get(path);
    if (url) imageUrls.set(path, url);
    else imageUrls.delete(path);
    if (!image.isConnected) return;
    if (url) image.src = url;
    else image.dispatchEvent(new Event("error"));
  }

  function renderCardImages(card, area) {
    const paths = cardImagePaths(card);
    if (!paths.length) {
      const placeholder = document.createElement("span");
      placeholder.className = "card-image-placeholder";
      placeholder.hidden = true;
      area.replaceChildren(placeholder);
      return;
    }
    // Imports append to the card. Preserve both decoded thumbnails and the grid's scroll position.
    let grid = area.querySelector(".card-image-grid");
    if (!grid) {
      grid = document.createElement("div");
      grid.className = "card-image-grid";
      area.replaceChildren(grid);
    }
    grid.classList.toggle("scrollable", paths.length > 6);
    grid.style.setProperty("--image-columns", paths.length > 4 ? 3 : Math.min(paths.length, 2));
    for (let index = grid.childElementCount; index < paths.length; index += 1) {
      const tile = document.createElement("div");
      tile.className = "card-image-tile";
      const image = document.createElement("img");
      image.alt = "图片 " + (index + 1);
      image.dataset.path = paths[index];
      image.draggable = false;
      image.decoding = "async";
      image.addEventListener("error", () => {
        const message = document.createElement("span");
        message.className = "card-image-placeholder";
        message.textContent = "图片无法显示";
        tile.replaceChildren(message);
      }, { once: true });
      tile.appendChild(image);
      grid.appendChild(tile);
      imageObserver.observe(image);
    }
  }

  function updateComposerRows() {
    const rows = currentDrawingPage() && input.value.includes("\n") ? 2 : 1;
    if (input.rows !== rows) input.rows = rows;
  }

  function addCardLine(card) {
    finishInlineEdit();
    finishLinkEdit();
    selectCard(card.id, false, false);
    if (!input.value) input.value = card.text;
    input.value += "\n";
    updateComposerRows();
    input.focus();
    input.setSelectionRange(input.value.length, input.value.length);
    input.scrollTop = input.scrollHeight;
    captureEditor();
    queueSave();
  }

  function renderDrawingCards() {
    const page = currentDrawingPage();
    if (!page) return;
    finishInlineEdit();
    finishLinkEdit();
    imageObserver.disconnect();
    drawingCards.replaceChildren();
    for (const card of page.cards) drawingCards.appendChild(createDrawingCard(page, card));
    drawingCards.appendChild(addCardButton);
  }

  function createDrawingCard(page, card) {
    const element = document.createElement("div");
    element.className = "drawing-card glass";
    element.dataset.id = card.id;
    element.tabIndex = 0;
    element.setAttribute("role", "button");
    element.setAttribute("aria-label", card.text || "图片文字框");
    element.setAttribute("aria-pressed", String(page.selectedCardId === card.id));
    element.classList.toggle("selected", page.selectedCardId === card.id);
    const area = document.createElement("div");
    area.className = "card-image-area";
    renderCardImages(card, area);
    const text = document.createElement("div");
    text.className = "card-text";
    text.textContent = card.text;
    text.title = "双击修改文字";
    text.addEventListener("dblclick", (event) => {
      event.preventDefault();
      event.stopPropagation();
      startInlineEdit(page, card, text);
    });
    text.addEventListener("click", (event) => { if (text.isContentEditable) event.stopPropagation(); });
    text.addEventListener("input", () => {
      if (editingCard?.element !== text) return;
      flushInlineEdit();
      updateCardIndex(card);
      queueSave();
    });
    text.addEventListener("blur", () => { if (editingCard?.element === text) finishInlineEdit(); });
    text.addEventListener("keydown", (event) => {
      if (event.isComposing || !(event.key === "Escape" || (event.key === "Enter" && !event.shiftKey))) return;
      event.preventDefault();
      event.stopPropagation();
      finishInlineEdit();
      text.blur();
      saveState();
    });
    const deleteButton = document.createElement("button");
    deleteButton.type = "button";
    deleteButton.className = "card-delete";
    deleteButton.textContent = "×";
    deleteButton.title = "删除框";
    deleteButton.setAttribute("aria-label", "删除框");
    deleteButton.addEventListener("click", (event) => { event.stopPropagation(); deleteDrawingCard(page.id, card.id); });
    const actions = document.createElement("div");
    actions.className = "card-actions";
    const newline = cardAction("card-newline", "换行");
    newline.addEventListener("click", (event) => {
      event.stopPropagation();
      addCardLine(card);
    });
    actions.appendChild(newline);
    const caption = document.createElement("div");
    caption.className = "card-caption";
    caption.append(text, actions);
    element.append(area, caption, deleteButton);
    renderCardLink(page, card, element);
    element.addEventListener("click", () => selectCard(card.id));
    element.addEventListener("contextmenu", (event) => {
      selectCard(card.id, false, false);
      openDeleteMenu(event, "card", card.id, page.id);
    });
    element.addEventListener("keydown", (event) => {
      if (event.target.isContentEditable || event.target.closest("button, .card-link-row")) return;
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); selectCard(card.id); }
    });
    element.addEventListener("dragover", (event) => { event.preventDefault(); event.dataTransfer.dropEffect = "copy"; element.classList.add("drag-over"); });
    element.addEventListener("dragleave", (event) => { if (!element.contains(event.relatedTarget)) element.classList.remove("drag-over"); });
    element.addEventListener("drop", (event) => {
      event.preventDefault();
      event.stopPropagation();
      element.classList.remove("drag-over");
      const files = [...(event.dataTransfer?.files || [])];
      if (files.length) {
        importCardImages(page, card, () => files.map((file) => () => imageRequestFromFile(file)));
        return;
      }
      const request = imageRequestFromTransfer(event.dataTransfer);
      if (hasTransferContent(request)) importCardImage(page, card, () => Promise.resolve(request));
      else setSaveStatus("拖放内容不支持：请使用图片文件或图片链接", true);
    });
    return element;
  }

  function imageRequestFromFile(file) {
    return new Promise((resolve, reject) => {
      if (file.size > 50 * 1024 * 1024) { reject(new Error("图片过大，请使用小于 50 MB 的图片")); return; }
      const reader = new FileReader();
      reader.onload = () => resolve({ dataUrl: reader.result });
      reader.onerror = () => reject(new Error("无法读取图片"));
      reader.onabort = () => reject(new Error("图片读取已取消"));
      reader.readAsDataURL(file);
    });
  }

  function transferValue(dataTransfer, type) {
    try { return dataTransfer?.getData(type) || ""; }
    catch (_) { return ""; }
  }

  function imageRequestFromTransfer(dataTransfer) {
    return {
      html: transferValue(dataTransfer, "text/html"),
      uriList: transferValue(dataTransfer, "text/uri-list"),
      text: transferValue(dataTransfer, "text/plain"),
      downloadUrl: transferValue(dataTransfer, "DownloadURL") || transferValue(dataTransfer, "downloadurl"),
    };
  }

  function hasTransferContent(request) {
    return Object.values(request).some((value) => typeof value === "string" && value.trim());
  }

  function hasImageReference(request) {
    const html = request.html || "";
    const references = `${request.uriList || ""}\n${request.text || ""}\n${request.downloadUrl || ""}`;
    return /<img\b/i.test(html)
      || /data:image\/[a-z0-9.+-]+[;,]/i.test(`${html}\n${references}`)
      || /(?:https?|file):\/\/[^\s"'<>]+\.(?:png|jpe?g|webp|bmp|gif)(?:[?#][^\s"'<>]*)?/i.test(references);
  }

  function importImageThroughBridge(payload) {
    const serialized = JSON.stringify(payload);
    if (typeof storageBridge.importImageAsync !== "function" || !storageBridge.imageImported?.connect) {
      return new Promise((resolve, reject) => {
        try { storageBridge.importImage(serialized, resolve); }
        catch (error) { reject(error); }
      });
    }
    const requestId = `image-${uid()}`;
    return new Promise((resolve, reject) => {
      const timer = window.setTimeout(() => {
        imageImportRequests.delete(requestId);
        reject(new Error("图片导入超时，请重试"));
      }, 20000);
      imageImportRequests.set(requestId, { resolve, reject, timer });
      try { storageBridge.importImageAsync(requestId, serialized); }
      catch (error) {
        window.clearTimeout(timer);
        imageImportRequests.delete(requestId);
        reject(error);
      }
    });
  }

  function imageRequests(payload) {
    return (Array.isArray(payload) ? payload : [payload]).map((request) => () => request);
  }

  function importCardImage(page, card, getPayload) {
    return importCardImages(page, card, async () => imageRequests(await getPayload()));
  }

  function importCardImages(page, card, getRequests) {
    const exists = () => state.drawingPages.includes(page) && page.cards.includes(card);
    if (!ready || !exists()) return;
    if (!storageBridge) { setSaveStatus("请通过 app.pyw 导入图片", true); return; }
    if (page.id === state.activePageId) selectCard(card.id);
    const previous = pendingImages.get(card.id) || Promise.resolve();
    const batch = previous.then(async () => {
      if (!exists()) return;
      setSaveStatus("正在保存图片…");
      const failures = [];
      try {
        const requests = await getRequests();
        for (const getPayload of requests) {
          if (!exists()) return;
          try {
            const payload = await getPayload();
            if (!exists()) return;
            const response = await importImageThroughBridge(payload);
            const result = typeof response === "string" ? JSON.parse(response) : response;
            if (!result.ok) throw new Error(result.error);
            if (!exists()) return;
            card.images = [...cardImagePaths(card), result.image];
            card.image = card.images[0];
            imageUrls.set(result.image, result.url);
            if (page.id === state.activePageId) {
              const area = drawingCards.querySelector(`[data-id="${CSS.escape(card.id)}"] .card-image-area`);
              if (area) renderCardImages(card, area);
            }
            queueSave();
          } catch (error) {
            failures.push(error?.message || "图片导入失败");
          }
        }
      } catch (error) {
        failures.push(error?.message || "图片导入失败");
      }
      if (exists()) saveState(failures.length === 1 ? failures[0]
        : failures.length > 1 ? `${failures.length} 张图片未导入：${failures[0]}` : "");
    }).finally(() => {
      if (pendingImages.get(card.id) === batch) pendingImages.delete(card.id);
    });
    pendingImages.set(card.id, batch);
    return batch;
  }

  function imageDropTarget(x, y) {
    drawingCards.querySelectorAll(".drag-over").forEach((element) => element.classList.remove("drag-over"));
    if (!ready || !currentDrawingPage() || x < 0 || y < 0) return null;
    return document.elementFromPoint(x, y)?.closest(".drawing-card") || null;
  }
  window.previewImageDrop = (x, y) => imageDropTarget(x, y)?.classList.add("drag-over");
  window.showImageImportError = (message) => {
    drawingCards.querySelectorAll(".drag-over").forEach((element) => element.classList.remove("drag-over"));
    setSaveStatus(message || "无法读取图片来源", true);
  };
  window.receiveNativeImageDrop = (request, x, y) => {
    const element = imageDropTarget(x, y);
    const page = currentDrawingPage();
    const card = page?.cards.find((item) => item.id === element?.dataset.id);
    if (card) return importCardImage(page, card, () => Promise.resolve(request));
    if (ready) setSaveStatus("请将图片拖到图文框内", true);
    return Promise.resolve(false);
  };
  window.receiveNativeClipboardImage = (request, clipboardText = "") => {
    const editor = document.activeElement;
    if (editor?.matches(".card-link-input")) {
      if (clipboardText) {
        editor.setRangeText(clipboardText, editor.selectionStart, editor.selectionEnd, "end");
        editor.dispatchEvent(new InputEvent("input", { bubbles: true, inputType: "insertFromPaste", data: clipboardText }));
      }
      return Promise.resolve(false);
    }
    const page = currentDrawingPage();
    const card = page?.cards.find((item) => item.id === page.selectedCardId);
    if (card) return importCardImage(page, card, () => Promise.resolve(request));
    if (ready && page) setSaveStatus("请先选中一个框再粘贴图片", true);
    return Promise.resolve(false);
  };

  function bubbleRadius(node) { return node.size / 2; }

  function availableCanvasWidth() {
    return Math.max(320, viewport.clientWidth - indexPanel.offsetWidth - 42);
  }

  function formatNodeTime(timestamp) {
    const date = new Date(timestamp || Date.now());
    const pad = (value) => String(value).padStart(2, "0");
    return `${pad(date.getMonth() + 1)}/${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
  }

  function velocityFor(id) {
    if (!motion.has(id)) motion.set(id, { vx: 0, vy: 0 });
    return motion.get(id);
  }

  function screenToWorld(clientX, clientY) {
    const rect = viewport.getBoundingClientRect();
    return {
      x: (clientX - rect.left - camera.x) / camera.scale,
      y: (clientY - rect.top - camera.y) / camera.scale,
    };
  }

  function makeNode(text, parentId) {
    const parent = parentId ? state.nodes.find((node) => node.id === parentId) : null;
    const isChild = Boolean(parent);
    const rootSize = 132 + Math.random() * 52;
    const size = isChild ? clamp(parent.size * (.62 + Math.random() * .08), 82, 124) : rootSize;
    const bounds = viewport.getBoundingClientRect();
    let x;
    let y;

    if (parent) {
      const angle = Math.random() * Math.PI * 2;
      const distance = bubbleRadius(parent) + size / 2 + 52 + Math.random() * 30;
      x = parent.x + Math.cos(angle) * distance;
      y = parent.y + Math.sin(angle) * distance;
    } else {
      x = (availableCanvasWidth() * (.18 + Math.random() * .64) - camera.x) / camera.scale;
      y = (bounds.height * (.2 + Math.random() * .62) - camera.y) / camera.scale;
    }

    const node = {
      id: uid(), text, parentId: parent?.id || null, x, y, size,
      hue: 215 + Math.round(Math.random() * 75),
      createdAt: Date.now(),
    };
    state.nodes.push(node);
    resolveCollisions(node.id, 18);
    state.nodes.forEach((item) => keepPartVisible(item));
    return node;
  }

  function addBubbleElement(node) {
    const el = document.createElement("div");
    el.className = `bubble${node.parentId ? " child" : ""}`;
    el.dataset.id = node.id;
    el.setAttribute("role", "button");
    el.setAttribute("tabindex", "0");
    el.setAttribute("aria-label", `${node.parentId ? "分支" : "主题"}：${node.text}`);
    const text = document.createElement("span");
    text.className = "bubble-text";
    text.textContent = node.text;
    const time = document.createElement("time");
    time.className = "bubble-time";
    time.dateTime = new Date(node.createdAt || Date.now()).toISOString();
    time.textContent = formatNodeTime(node.createdAt);
    text.title = node.text;
    el.append(text, time);
    el.style.width = `${node.size}px`;
    el.style.height = `${node.size}px`;
    el.style.fontSize = `${clamp(node.size / 8.4, 12, 21)}px`;
    el.style.setProperty("--hue", node.hue);
    el.addEventListener("pointerdown", startBubbleDrag);
    el.addEventListener("mouseenter", () => {
      if (state.theme !== "monochrome") revealBubble(node.id, true);
    });
    el.addEventListener("mouseleave", () => {
      if (focusedRevealId !== node.id) revealBubble(node.id, false);
    });
    el.addEventListener("contextmenu", openContextMenu);
    el.addEventListener("keydown", (event) => {
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); selectNode(node.id); }
    });
    layer.appendChild(el);
    elements.set(node.id, el);
    positionElement(node);
    requestAnimationFrame(() => {
      const isOverflowing = text.scrollHeight > text.clientHeight + 1 || text.scrollWidth > text.clientWidth + 1;
      text.classList.toggle("overflowing", isOverflowing);
    });
  }

  function positionElement(node) {
    const el = elements.get(node.id);
    if (!el) return;
    if (el._positionX === node.x && el._positionY === node.y) return;
    el._positionX = node.x;
    el._positionY = node.y;
    el.style.left = `${node.x}px`;
    el.style.top = `${node.y}px`;
  }

  function renderAll(refreshIndex = true) {
    layer.innerHTML = "";
    elements.clear();
    state.nodes.forEach(addBubbleElement);
    renderConnections();
    updateEmptyState();
    if (refreshIndex) {
      applyCamera();
      renderIndex();
    }
    if (focusedRevealId) requestAnimationFrame(() => revealBubble(focusedRevealId, true));
  }

  function updateCardIndex(card) {
    const item = indexList.querySelector('[data-id="' + CSS.escape(card.id) + '"]');
    if (!item) return;
    item.dataset.search = card.text.toLocaleLowerCase();
    item.setAttribute("aria-label", card.text + "，创建于 " + formatNodeTime(card.createdAt));
    item.querySelector(".bubble-index-copy").textContent = card.text || "（无文字）";
    const element = drawingCards.querySelector('[data-id="' + CSS.escape(card.id) + '"]');
    element?.setAttribute("aria-label", card.text || "图片文字框");
  }

  function renderIndex() {
    indexList.innerHTML = "";
    const page = currentDrawingPage();
    const ordered = [...(page ? page.cards : state.nodes)].sort((a, b) => a.createdAt - b.createdAt);
    if (!ordered.length) {
      const empty = document.createElement("p");
      empty.className = "bubble-index-empty";
      empty.textContent = page ? "还没有图文框" : "还没有气泡";
      indexList.appendChild(empty);
      return;
    }

    ordered.forEach((node) => {
      const item = document.createElement("button");
      item.type = "button";
      item.className = "bubble-index-item";
      item.dataset.id = node.id;
      item.dataset.search = node.text.toLocaleLowerCase();
      item.style.setProperty("--hue", node.hue ?? 240);
      item.setAttribute("role", "listitem");
      item.setAttribute("aria-label", `${node.text}，创建于 ${formatNodeTime(node.createdAt)}`);

      const copy = document.createElement("span");
      copy.className = "bubble-index-copy";
      copy.textContent = node.text || (page ? "（无文字）" : "");
      const date = document.createElement("time");
      date.className = "bubble-index-date";
      date.dateTime = new Date(node.createdAt).toISOString();
      date.textContent = formatNodeTime(node.createdAt);
      item.append(copy, date);
      item.classList.toggle("active", node.id === (page ? page.selectedCardId : selectedId));
      item.addEventListener("click", () => page ? selectCard(node.id, true) : focusBubble(node.id));
      indexList.appendChild(item);
    });
  }

  function expandedBubbleSize(node) {
    const fontSize = clamp(node.size / 8.4, 12, 21);
    const textUnits = Array.from(node.text).reduce((total, character) => total + (/\p{Script=Han}/u.test(character) ? 1 : .58), 0);
    for (let size = Math.max(130, node.size * 1.28); size <= 420; size += 14) {
      const unitsPerLine = Math.max(4, size * .7 / (fontSize * .95));
      const lines = Math.ceil(textUnits / unitsPerLine);
      const contentHeight = lines * fontSize * 1.25 + 30;
      if (contentHeight <= size * .68) return Math.round(size);
    }
    return 420;
  }

  function revealBubble(id, shouldReveal) {
    const node = state.nodes.find((item) => item.id === id);
    const el = elements.get(id);
    if (!node || !el) return;
    if (!shouldReveal) {
      el.classList.remove("revealed");
      return;
    }
    const expandedSize = expandedBubbleSize(node);
    el.style.setProperty("--expanded-size", `${expandedSize}px`);
    el.classList.add("revealed");
    if (state.theme !== "monochrome") nudgeNeighbors(id, expandedSize / node.size);
  }

  function updateIndexSelection() {
    const page = currentDrawingPage();
    const activeId = page ? page.selectedCardId : selectedId;
    indexList.querySelector(".active")?.classList.remove("active");
    if (activeId) indexList.querySelector('[data-id="' + CSS.escape(activeId) + '"]')?.classList.add("active");
  }

  function focusBubble(id) {
    const node = state.nodes.find((item) => item.id === id);
    if (!node) return;
    if (focusedRevealId && focusedRevealId !== id) revealBubble(focusedRevealId, false);
    if (selectedId !== id) selectNode(id);
    focusedRevealId = id;
    revealBubble(id, true);

    const expandedSize = expandedBubbleSize(node);
    const canvasWidth = availableCanvasWidth();
    const targetScale = clamp(Math.min(1.25, (canvasWidth - 72) / expandedSize, (viewport.clientHeight - 110) / expandedSize), .62, 1.25);
    camera.scale = targetScale;
    camera.x = canvasWidth / 2 - node.x * targetScale;
    camera.y = viewport.clientHeight / 2 - node.y * targetScale;
    world.classList.add("focusing");
    applyCamera();
    window.setTimeout(() => world.classList.remove("focusing"), 520);

    updateIndexSelection();
    const item = indexList.querySelector(`[data-id="${CSS.escape(id)}"]`);
    item?.scrollIntoView({ behavior: state.theme === "monochrome" ? "auto" : "smooth", block: "center" });
    queueSave();
  }

  function positionConnections() {
    for (const entry of connections.values()) {
      const { node, parent } = entry;
      if (entry.x1 === parent.x && entry.y1 === parent.y &&
          entry.x2 === node.x && entry.y2 === node.y) continue;
      entry.x1 = parent.x;
      entry.y1 = parent.y;
      entry.x2 = node.x;
      entry.y2 = node.y;
      const dx = node.x - parent.x, dy = node.y - parent.y;
      const distance = Math.hypot(dx, dy);
      const bend = Math.min(70, distance * .22);
      const midX = (parent.x + node.x) / 2 - (distance ? dy / distance : 0) * bend;
      const midY = (parent.y + node.y) / 2 + (distance ? dx / distance : 0) * bend;
      entry.path.setAttribute("d", `M ${parent.x} ${parent.y} Q ${midX} ${midY} ${node.x} ${node.y}`);
    }
  }

  function renderConnections() {
    if (!svg.firstElementChild) {
      svg.innerHTML = '<defs><linearGradient id="lineGradient" x1="0" y1="0" x2="1" y2="1">' +
        '<stop offset="0" stop-color="#b8c5ff" stop-opacity=".75"/>' +
        '<stop offset="1" stop-color="#8b75d8" stop-opacity=".24"/></linearGradient></defs>';
    }
    const byId = new Map(state.nodes.map((node) => [node.id, node]));
    for (const [id, entry] of connections) {
      if (!byId.has(byId.get(id)?.parentId)) {
        entry.path.remove();
        connections.delete(id);
      }
    }
    for (const node of state.nodes) {
      const parent = byId.get(node.parentId);
      if (!parent) continue;
      let entry = connections.get(node.id);
      if (!entry) {
        const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
        path.setAttribute("class", "connection");
        svg.appendChild(path);
        entry = { path };
        connections.set(node.id, entry);
      }
      entry.node = node;
      entry.parent = parent;
    }
    positionConnections();
  }

  function updateEmptyState() { emptyState.classList.toggle("hidden", state.nodes.length > 0); }

  function selectNode(id) {
    if (currentDrawingPage()) return;
    const nextId = selectedId === id ? null : id;
    if (focusedRevealId && nextId !== focusedRevealId) {
      revealBubble(focusedRevealId, false);
      focusedRevealId = null;
    }
    selectedId = nextId;
    updateHomeEditor();
    updateIndexSelection();
    input.focus();
    queueSave();
  }

  function updateHomeEditor() {
    elements.forEach((el, nodeId) => el.classList.toggle("selected", nodeId === selectedId));
    const selected = state.nodes.find((node) => node.id === selectedId);
    selectionDot.classList.toggle("visible", Boolean(selected));
    parentHint.textContent = selected ? `将连接到「${selected.text}」` : "";
    input.placeholder = selected ? "输入分支内容，按 Enter 创建…" : "输入一个想法，按 Enter 创建气泡…";
  }

  function startBubbleDrag(event) {
    if (event.button !== 0) return;
    event.stopPropagation();
    const id = event.currentTarget.dataset.id;
    const node = state.nodes.find((item) => item.id === id);
    const point = screenToWorld(event.clientX, event.clientY);
    interaction = {
      type: "bubble", id, startX: event.clientX, startY: event.clientY,
      offsetX: point.x - node.x, offsetY: point.y - node.y,
      lastX: node.x, lastY: node.y, lastTime: performance.now(), vx: 0, vy: 0, moved: false,
    };
    event.currentTarget.setPointerCapture(event.pointerId);
    event.currentTarget.classList.add("drag-active");
    viewport.classList.add("dragging");
  }

  function startPan(event) {
    if (event.button !== 0 || event.target.closest(".topbar, .composer")) return;
    interaction = { type: "pan", startX: event.clientX, startY: event.clientY, cameraX: camera.x, cameraY: camera.y, moved: false };
    viewport.setPointerCapture(event.pointerId);
    viewport.classList.add("panning");
  }

  function onPointerMove(event) {
    if (!interaction) return;
    const dx = event.clientX - interaction.startX;
    const dy = event.clientY - interaction.startY;
    interaction.moved ||= Math.hypot(dx, dy) > 3;
    if (interaction.type === "pan") {
      camera.x = interaction.cameraX + dx;
      camera.y = interaction.cameraY + dy;
      applyCamera();
      queueSave();
      return;
    }
    const node = state.nodes.find((item) => item.id === interaction.id);
    const point = screenToWorld(event.clientX, event.clientY);
    const nextX = point.x - interaction.offsetX;
    const nextY = point.y - interaction.offsetY;
    const now = performance.now();
    const elapsedFrames = clamp((now - interaction.lastTime) / 16.67, .5, 3);
    const instantVx = (nextX - interaction.lastX) / elapsedFrames;
    const instantVy = (nextY - interaction.lastY) / elapsedFrames;
    interaction.vx = interaction.vx * .55 + instantVx * .45;
    interaction.vy = interaction.vy * .55 + instantVy * .45;
    node.x = nextX;
    node.y = nextY;
    keepPartVisible(node);
    interaction.lastX = nextX;
    interaction.lastY = nextY;
    interaction.lastTime = now;
    if (state.theme !== "monochrome") applyDragImpulse(node, interaction.vx, interaction.vy);
    scheduleRender();
    queueSave();
  }

  function endPointer(event) {
    if (!interaction) return;
    if (interaction.type === "bubble") {
      const el = elements.get(interaction.id);
      el?.classList.remove("drag-active");
      const velocity = velocityFor(interaction.id);
      velocity.vx = interaction.vx * .32;
      velocity.vy = interaction.vy * .32;
      capVelocity(velocity, 6);
      if (!interaction.moved) selectNode(interaction.id);
      startPhysics();
    } else if (!interaction.moved && event.target === viewport) {
      selectNode(null);
    }
    interaction = null;
    viewport.classList.remove("panning", "dragging");
    saveState();
  }

  function forEachNearbyPair(callback) {
    const grid = new Map();
    const cellSize = 210;
    for (const node of state.nodes) {
      const x = Math.floor(node.x / cellSize), y = Math.floor(node.y / cellSize);
      const key = `${x},${y}`;
      if (!grid.has(key)) grid.set(key, { x, y, nodes: [] });
      grid.get(key).nodes.push(node);
    }
    for (const cell of grid.values()) {
      for (let dx = 0; dx <= 1; dx += 1) {
        for (let dy = dx === 0 ? 0 : -1; dy <= 1; dy += 1) {
          const neighbor = grid.get(`${cell.x + dx},${cell.y + dy}`);
          if (!neighbor) continue;
          for (let i = 0; i < cell.nodes.length; i += 1) {
            for (let j = neighbor === cell ? i + 1 : 0; j < neighbor.nodes.length; j += 1) {
              callback(cell.nodes[i], neighbor.nodes[j]);
            }
          }
        }
      }
    }
  }

  function resolveCollisions(anchorId, iterations = 8) {
    const anchor = state.nodes.find((node) => node.id === anchorId);
    for (let step = 0; step < iterations; step += 1) {
      let changed = false;
      forEachNearbyPair((a, b) => {
        let dx = b.x - a.x;
        let dy = b.y - a.y;
        let distance = Math.hypot(dx, dy);
        const minimum = bubbleRadius(a) + bubbleRadius(b) + 13;
        if (distance >= minimum) return;
        if (distance < .1) { dx = Math.random() - .5; dy = Math.random() - .5; distance = Math.hypot(dx, dy); }
        const overlap = minimum - distance;
        const nx = dx / distance;
        const ny = dy / distance;
        const aLocked = a.id === anchor?.id;
        const bLocked = b.id === anchor?.id;
        const aShare = aLocked ? 0 : bLocked ? 1 : .5;
        const bShare = bLocked ? 0 : aLocked ? 1 : .5;
        a.x -= nx * overlap * aShare;
        a.y -= ny * overlap * aShare;
        b.x += nx * overlap * bShare;
        b.y += ny * overlap * bShare;
        changed = true;
      });
      if (!changed) break;
    }
  }

  function applyDragImpulse(source, dragVx, dragVy) {
    const speed = Math.hypot(dragVx, dragVy);
    state.nodes.forEach((node) => {
      if (node.id === source.id) return;
      let dx = node.x - source.x;
      let dy = node.y - source.y;
      let distance = Math.hypot(dx, dy);
      const minimum = bubbleRadius(source) + bubbleRadius(node) + 14;
      if (distance >= minimum) return;
      if (distance < .1) { dx = 1; dy = 0; distance = 1; }
      const nx = dx / distance;
      const ny = dy / distance;
      const overlap = minimum - distance;
      const impulse = clamp(speed * .48 + overlap * .12, 1.8, 9);
      const velocity = velocityFor(node.id);
      velocity.vx += nx * impulse + dragVx * .16;
      velocity.vy += ny * impulse + dragVy * .16;
      capVelocity(velocity, 10);
      node.x += nx * Math.min(overlap * .18, 5);
      node.y += ny * Math.min(overlap * .18, 5);
    });
    startPhysics();
  }

  function nudgeNeighbors(id, scale) {
    const source = state.nodes.find((node) => node.id === id);
    if (!source) return;
    const expandedRadius = bubbleRadius(source) * scale;
    state.nodes.forEach((node) => {
      if (node.id === id) return;
      let dx = node.x - source.x;
      let dy = node.y - source.y;
      let distance = Math.hypot(dx, dy) || 1;
      const minimum = expandedRadius + bubbleRadius(node) + 14;
      if (distance < minimum) {
        const overlap = minimum - distance;
        const velocity = velocityFor(node.id);
        velocity.vx += (dx / distance) * clamp(2 + overlap * .1, 2, 6);
        velocity.vy += (dy / distance) * clamp(2 + overlap * .1, 2, 6);
        capVelocity(velocity, 8);
      }
    });
    startPhysics();
  }

  function startPhysics() {
    if (physicsFrame || state.theme === "monochrome") return;
    layer.classList.add("physics-active");
    lastPhysicsTime = performance.now();
    physicsFrame = requestAnimationFrame(runPhysics);
  }

  function capVelocity(velocity, maximum = 10) {
    const speed = Math.hypot(velocity.vx, velocity.vy);
    if (speed <= maximum) return;
    const ratio = maximum / speed;
    velocity.vx *= ratio;
    velocity.vy *= ratio;
  }

  function keepPartVisible(node, velocity = null, bounds = null) {
    bounds ??= { width: availableCanvasWidth(), height: viewport.clientHeight };
    const radius = bubbleRadius(node);
    const visiblePart = Math.min(radius * .55, 34 / camera.scale);
    const left = -camera.x / camera.scale - radius + visiblePart;
    const right = (bounds.width - camera.x) / camera.scale + radius - visiblePart;
    const top = -camera.y / camera.scale - radius + visiblePart;
    const bottom = (bounds.height - camera.y) / camera.scale + radius - visiblePart;

    if (node.x < left) {
      node.x = left;
      if (velocity?.vx < 0) velocity.vx = Math.min(-velocity.vx * .34, 4);
    } else if (node.x > right) {
      node.x = right;
      if (velocity?.vx > 0) velocity.vx = Math.max(-velocity.vx * .34, -4);
    }
    if (node.y < top) {
      node.y = top;
      if (velocity?.vy < 0) velocity.vy = Math.min(-velocity.vy * .34, 4);
    } else if (node.y > bottom) {
      node.y = bottom;
      if (velocity?.vy > 0) velocity.vy = Math.max(-velocity.vy * .34, -4);
    }
  }

  function runPhysics(now) {
    physicsFrame = 0;
    const dt = clamp((now - lastPhysicsTime) / 16.67, .5, 2);
    lastPhysicsTime = now;
    const draggedId = interaction?.type === "bubble" ? interaction.id : null;
    let moving = false;
    const bounds = { width: availableCanvasWidth(), height: viewport.clientHeight };
    const damping = Math.pow(.88, dt);

    state.nodes.forEach((node) => {
      if (node.id === draggedId) return;
      const velocity = velocityFor(node.id);
      node.x += velocity.vx * dt;
      node.y += velocity.vy * dt;
      velocity.vx *= damping;
      velocity.vy *= damping;
      capVelocity(velocity, 10);
      keepPartVisible(node, velocity, bounds);
      if (Math.hypot(velocity.vx, velocity.vy) < .08) velocity.vx = velocity.vy = 0;
      else moving = true;
    });

    forEachNearbyPair((a, b) => {
      let dx = b.x - a.x;
      let dy = b.y - a.y;
      let distance = Math.hypot(dx, dy);
      const minimum = bubbleRadius(a) + bubbleRadius(b) + 13;
      if (distance >= minimum) return;
      if (distance < .1) { dx = 1; dy = 0; distance = 1; }
      const nx = dx / distance;
      const ny = dy / distance;
      const overlap = minimum - distance;
      if (overlap < .05) return;
      const aLocked = a.id === draggedId;
      const bLocked = b.id === draggedId;
      const aShare = aLocked ? 0 : bLocked ? 1 : .5;
      const bShare = bLocked ? 0 : aLocked ? 1 : .5;
      a.x -= nx * overlap * aShare * .7;
      a.y -= ny * overlap * aShare * .7;
      b.x += nx * overlap * bShare * .7;
      b.y += ny * overlap * bShare * .7;

      const va = velocityFor(a.id);
      const vb = velocityFor(b.id);
      const closingSpeed = (vb.vx - va.vx) * nx + (vb.vy - va.vy) * ny;
      const bounce = clamp(-closingSpeed * .52 + overlap * .045, 0, 6);
      if (!aLocked) { va.vx -= nx * bounce * (bLocked ? 1 : .5); va.vy -= ny * bounce * (bLocked ? 1 : .5); }
      if (!bLocked) { vb.vx += nx * bounce * (aLocked ? 1 : .5); vb.vy += ny * bounce * (aLocked ? 1 : .5); }
      capVelocity(va, 10);
      capVelocity(vb, 10);
      moving = true;
    });

    state.nodes.forEach((node) => {
      keepPartVisible(node, velocityFor(node.id), bounds);
      positionElement(node);
    });
    positionConnections();
    if (moving || draggedId) physicsFrame = requestAnimationFrame(runPhysics);
    else {
      layer.classList.remove("physics-active");
      saveState();
    }
  }

  function scheduleRender() {
    if (animationFrame) return;
    animationFrame = requestAnimationFrame(() => {
      animationFrame = 0;
      state.nodes.forEach(positionElement);
      positionConnections();
    });
  }

  function applyCamera() {
    const page = currentDrawingPage();
    if (page) {
      drawingCards.style.zoom = page.scale || 1;
      zoomLabel.textContent = `${Math.round((page.scale || 1) * 100)}%`;
      return;
    }
    world.style.transform = `translate3d(${camera.x}px, ${camera.y}px, 0) scale(${camera.scale})`;
    zoomLabel.textContent = `${Math.round(camera.scale * 100)}%`;
  }

  function setZoom(nextScale, focalX = viewport.clientWidth / 2, focalY = viewport.clientHeight / 2) {
    const page = currentDrawingPage();
    if (page) {
      page.scale = clamp(nextScale, .42, 2.2);
      applyCamera();
      queueSave();
      return;
    }
    const previous = camera.scale;
    const next = clamp(nextScale, .42, 2.2);
    const worldX = (focalX - camera.x) / previous;
    const worldY = (focalY - camera.y) / previous;
    camera.scale = next;
    camera.x = focalX - worldX * next;
    camera.y = focalY - worldY * next;
    applyCamera();
    queueSave();
  }

  function openContextMenu(event) {
    openDeleteMenu(event, "bubble", event.currentTarget.dataset.id);
  }

  function openDeleteMenu(event, kind, id, pageId = null) {
    event.preventDefault();
    event.stopPropagation();
    contextNodeId = id;
    contextKind = kind;
    contextPageId = pageId;
    $("#delete-label").textContent = kind === "page" ? "删除页面" : kind === "card" ? "删除框" : "删除气泡";
    $("#paste-image").hidden = kind !== "card";
    const menuWidth = 170;
    const menuHeight = kind === "card" ? 100 : 58;
    contextMenu.style.left = `${clamp(event.clientX, 8, window.innerWidth - menuWidth - 8)}px`;
    contextMenu.style.top = `${clamp(event.clientY, 8, window.innerHeight - menuHeight - 8)}px`;
    contextMenu.classList.add("open");
    contextMenu.setAttribute("aria-hidden", "false");
  }

  function closeContextMenu() {
    contextMenu.classList.remove("open");
    contextMenu.setAttribute("aria-hidden", "true");
    contextNodeId = null;
    contextKind = "bubble";
    contextPageId = null;
  }

  function deleteBubble(id) {
    const target = state.nodes.find((node) => node.id === id);
    if (!target) return;
    rememberDeletion({
      node: target, index: state.nodes.indexOf(target),
      children: state.nodes.filter((node) => node.parentId === id).map((node) => node.id),
    });
    state.nodes.forEach((node) => {
      if (node.parentId === id) node.parentId = target.parentId;
    });
    state.nodes = state.nodes.filter((node) => node.id !== id);
    motion.delete(id);
    if (focusedRevealId === id) focusedRevealId = null;
    selectedId = null;
    closeContextMenu();
    renderAll();
    selectNode(null);
    input.blur();
    saveState();
  }

  $("#composer").addEventListener("submit", (event) => {
    event.preventDefault();
    if (!ready) return;
    if (currentDrawingPage()) {
      const page = currentDrawingPage();
      const card = page.cards.find((item) => item.id === page.selectedCardId);
      if (!card || !input.value.trim()) return;
      card.text = input.value;
      page.draft = "";
      input.value = "";
      updateComposerRows();
      updateCardText();
      saveState();
      return;
    }
    const text = input.value.trim();
    if (!text) return;
    const node = makeNode(text, selectedId);
    input.value = "";
    addBubbleElement(node);
    renderConnections();
    updateEmptyState();
    renderIndex();
    saveState();
    requestAnimationFrame(() => selectNode(node.id));
  });

  $("#delete-bubble").addEventListener("click", (event) => {
    event.stopPropagation();
    if (contextKind === "card") deleteDrawingCard(contextPageId, contextNodeId);
    else if (contextKind === "page") deleteDrawingPage(contextNodeId);
    else deleteBubble(contextNodeId);
  });
  $("#paste-image").addEventListener("click", (event) => {
    event.preventDefault();
    event.stopPropagation();
    const pageId = contextPageId;
    const cardId = contextNodeId;
    closeContextMenu();
    const page = state.drawingPages.find((item) => item.id === pageId);
    const card = page?.cards.find((item) => item.id === cardId);
    if (!page || !card) { setSaveStatus("图文框已不存在，无法粘贴图片", true); return; }
    if (!storageBridge || typeof storageBridge.clipboardImage !== "function") {
      setSaveStatus("无法读取系统剪贴板图片", true);
      return;
    }
    const clipboard = new Promise((resolve) => storageBridge.clipboardImage(resolve));
    importCardImage(page, card, async () => {
      const response = await clipboard;
      const result = typeof response === "string" ? JSON.parse(response) : response;
      if (!result?.ok) throw new Error(result?.error || "剪贴板中没有图片或图片链接");
      if (!result.payload || typeof result.payload !== "object") throw new Error("剪贴板没有可导入的图片");
      return result.payload;
    });
  });
  document.addEventListener("pointerdown", (event) => {
    if (!event.target.closest("#context-menu")) closeContextMenu();
  });
  window.addEventListener("blur", closeContextMenu);

  function locateSearchMatch() {
    const query = searchInput.value.trim().toLocaleLowerCase();
    const items = [...indexList.querySelectorAll(".bubble-index-item")];
    items.forEach((item) => item.classList.remove("search-match"));
    if (!query) return null;
    const match = items.find((item) => item.dataset.search.includes(query));
    if (!match) return null;
    void match.offsetWidth;
    match.classList.add("search-match");
    match.scrollIntoView({ behavior: state.theme === "monochrome" ? "auto" : "smooth", block: "center" });
    return match;
  }

  searchInput.addEventListener("input", locateSearchMatch);
  searchInput.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    event.preventDefault();
    const match = locateSearchMatch();
    if (match) {
      if (currentDrawingPage()) selectCard(match.dataset.id, true);
      else focusBubble(match.dataset.id);
    }
  });

  viewport.addEventListener("pointerdown", startPan);
  window.addEventListener("pointermove", onPointerMove);
  window.addEventListener("pointerup", endPointer);
  viewport.addEventListener("wheel", (event) => {
    event.preventDefault();
    const rect = viewport.getBoundingClientRect();
    setZoom(camera.scale * Math.exp(-event.deltaY * .0012), event.clientX - rect.left, event.clientY - rect.top);
  }, { passive: false });

  function activeScale() { return currentDrawingPage()?.scale || (currentDrawingPage() ? 1 : camera.scale); }
  function resetZoom() {
    const page = currentDrawingPage();
    if (page) page.scale = 1;
    else camera = { x: 0, y: 0, scale: 1 };
    applyCamera();
    queueSave();
  }
  $("#zoom-in").addEventListener("click", () => setZoom(activeScale() * 1.16));
  $("#zoom-out").addEventListener("click", () => setZoom(activeScale() / 1.16));
  zoomLabel.addEventListener("click", resetZoom);
  themeToggle.addEventListener("click", () => {
    if (!ready) return;
    state.theme = state.theme === "monochrome" ? "classic" : "monochrome";
    applyTheme();
    saveState();
  });
  $("#save-map").addEventListener("click", saveState);
  function updateCardText() {
    const page = currentDrawingPage();
    if (!page) return;
    const card = page.cards.find((item) => item.id === page.selectedCardId);
    const element = drawingCards.querySelector(`[data-id="${CSS.escape(page.selectedCardId || "")}"]`);
    if (element) {
      element.querySelector(".card-text").textContent = card?.text || "";
      element.setAttribute("aria-label", card?.text || "图片文字框");
    }
    if (card) updateCardIndex(card);
    if (searchInput.value) locateSearchMatch();
  }
  input.addEventListener("keydown", (event) => {
    if (event.key !== "Enter" || event.isComposing || event.keyCode === 229) return;
    if (currentDrawingPage() && event.shiftKey) return;
    event.preventDefault();
    $("#composer").requestSubmit();
  });
  input.addEventListener("input", () => {
    updateComposerRows();
    captureEditor();
    queueSave();
  });
  drawingBoard.addEventListener("scroll", () => {
    const page = currentDrawingPage();
    if (page) { page.scrollTop = drawingBoard.scrollTop; queueSave(); }
  }, { passive: true });
  drawingBoard.addEventListener("wheel", (event) => {
    if (!(event.ctrlKey || event.metaKey)) return;
    event.preventDefault();
    setZoom(activeScale() * Math.exp(-event.deltaY * .0012));
  }, { passive: false });
  document.addEventListener("dragover", (event) => event.preventDefault());
  document.addEventListener("drop", (event) => event.preventDefault());
  document.addEventListener("paste", (event) => {
    const page = currentDrawingPage();
    if (!ready || !page) return;
    const clipboard = event.clipboardData;
    const files = [...(clipboard?.files || [])].filter((item) => item.type.startsWith("image/"));
    const request = imageRequestFromTransfer(clipboard);
    if (!files.length && !hasImageReference(request)) return;
    event.preventDefault();
    const card = page.cards.find((item) => item.id === page.selectedCardId);
    if (!card) { setSaveStatus("请先选中一个框再粘贴图片", true); return; }
    if (files.length) importCardImages(page, card, () => files.map((file) => () => imageRequestFromFile(file)));
    else importCardImage(page, card, () => Promise.resolve(request));
  });
  $("#fullscreen").addEventListener("click", async () => {
    try {
      if (!document.fullscreenElement) await document.documentElement.requestFullscreen();
      else await document.exitFullscreen();
    } catch (_) { /* Fullscreen can be blocked by the host shell. */ }
  });

  window.addEventListener("keydown", (event) => {
    if (!ready) return;
    if ((event.ctrlKey || event.metaKey) && !event.shiftKey && !event.altKey &&
        event.key.toLowerCase() === "z" && deletedItems.length && !event.isComposing &&
        !document.activeElement?.matches("input, textarea, [contenteditable=true]")) {
      event.preventDefault();
      undoDeletion();
      return;
    }
    if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === "s") {
      event.preventDefault();
      saveState();
    }
    if (event.key === "Escape" && !document.fullscreenElement) selectNode(null);
    if ((event.ctrlKey || event.metaKey) && ["+", "=", "-", "0"].includes(event.key)) {
      event.preventDefault();
      if (event.key === "0") resetZoom();
      else setZoom(event.key === "-" ? activeScale() / 1.16 : activeScale() * 1.16);
    }
  });
  window.addEventListener("beforeunload", saveState);
  window.addEventListener("pagehide", saveState);
  window.setInterval(() => { if (ready && physicsFrame) saveState(); }, 3000);

  initialize();
})();
