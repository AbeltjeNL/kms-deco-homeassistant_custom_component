// KMSdeco: Home Assistant loads integration logos from brands.home-assistant.io only.
// This module rewrites the kmsdeco image URLs to the copies served by this integration.
(() => {
  if (window.__kmsdecoBrand) return;
  window.__kmsdecoBrand = true;

  const LOCAL = "/kmsdeco_brand/";
  const RE = /^https:\/\/brands\.home-assistant\.io\/(?:brands\/)?_\/kmsdeco\/(?:dark_)?(icon|logo)(@2x)?\.png(?:[?#].*)?$/;
  const fix = (url) => {
    if (typeof url !== "string") return url;
    const m = url.match(RE);
    return m ? `${LOCAL}${m[1]}${m[2] || ""}.png` : url;
  };
  const fixSrcset = (value) =>
    typeof value === "string"
      ? value.split(",").map((part) => {
          const [u, ...rest] = part.trim().split(/\s+/);
          return [fix(u), ...rest].join(" ");
        }).join(", ")
      : value;

  const setAttribute = Element.prototype.setAttribute;
  Element.prototype.setAttribute = function (name, value) {
    if (this instanceof HTMLImageElement) {
      const n = String(name).toLowerCase();
      if (n === "src") value = fix(value);
      else if (n === "srcset") value = fixSrcset(value);
    }
    return setAttribute.call(this, name, value);
  };
  for (const [prop, fn] of [["src", fix], ["srcset", fixSrcset]]) {
    const desc = Object.getOwnPropertyDescriptor(HTMLImageElement.prototype, prop);
    if (desc && desc.set) {
      Object.defineProperty(HTMLImageElement.prototype, prop, {
        ...desc,
        set(v) { desc.set.call(this, fn(v)); },
      });
    }
  }

  // Images rendered before this module was loaded (also inside shadow roots).
  const walk = (root) => {
    for (const el of root.querySelectorAll("*")) {
      if (el instanceof HTMLImageElement) {
        const src = el.getAttribute("src");
        if (src && fix(src) !== src) el.setAttribute("src", src);
      }
      if (el.shadowRoot) walk(el.shadowRoot);
    }
  };
  walk(document);
})();
