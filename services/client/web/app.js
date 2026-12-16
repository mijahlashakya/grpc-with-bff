const $ = (id) => document.getElementById(id);
const out = $("out");
const encinfo = $("encinfo");

// The WAAP viewer runs on the same host, port from a global or default 8090.
const WAAP_VIEWER = (window.WAAP_VIEWER_URL) || (location.protocol + "//" + location.hostname + ":8090/");
$("waaplink").href = WAAP_VIEWER;

function gatherPayload(rpc) {
  if (rpc === "search")
    return { query: $("q").value, max_results: Number($("q_max").value) || 0 };
  if (rpc === "create")
    return {
      sku: $("c_sku").value, name: $("c_name").value,
      price: Number($("c_price").value) || 0, stock: Number($("c_stock").value) || 0,
      tags: $("c_tags").value.split(",").map(s => s.trim()).filter(Boolean),
    };
  if (rpc === "get") return { id: Number($("g_id").value) || 0 };
  if (rpc === "list") return { limit: Number($("l_limit").value) || 0 };
  return {};
}

async function send(rpc) {
  const payload = gatherPayload(rpc);
  const encoding = $("encoding").value;
  let body, headers;

  if (encoding === "protobuf-bytes") {
    const bytes = window.PROTO.ENCODERS[rpc](payload);
    body = bytes;
    headers = { "Content-Type": "application/x-protobuf" };
    encinfo.textContent =
      "Browser serialized the request to protobuf (" + bytes.length + " bytes) before sending:\n" +
      window.PROTO.hexdump(bytes);
  } else {
    body = JSON.stringify(payload);
    headers = { "Content-Type": "application/json" };
    encinfo.textContent = "Browser sent JSON:\n" + body;
  }

  out.textContent = "...";
  try {
    const res = await fetch("/api/" + rpc, { method: "POST", headers, body });
    const json = await res.json();
    out.textContent = JSON.stringify(json, null, 2);
  } catch (e) {
    out.textContent = "request failed: " + e;
  }
}

document.querySelectorAll("button[data-rpc]").forEach(b => {
  b.addEventListener("click", () => send(b.dataset.rpc));
});
