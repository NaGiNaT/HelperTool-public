function json(statusCode, payload) {
  return {
    statusCode,
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  };
}

function header(headers, name) {
  if (!headers) {
    return "";
  }
  const wanted = name.toLowerCase();
  for (const [key, value] of Object.entries(headers)) {
    if (key.toLowerCase() === wanted) {
      return String(value || "");
    }
  }
  return "";
}

function readBody(event) {
  if (!event || event.body == null || event.body === "") {
    return {};
  }
  const raw = event.isBase64Encoded
    ? Buffer.from(event.body, "base64").toString("utf8")
    : event.body;
  return typeof raw === "string" ? JSON.parse(raw) : raw;
}

function readJob(body) {
  return {
    action: String(body.action || ""),
  };
}

module.exports.handler = async function (event) {
  const method = String(event.httpMethod || "GET").toUpperCase();
  if (method === "GET") {
    return {
      statusCode: 200,
      headers: { "Content-Type": "text/plain" },
      body: "helpertool",
    };
  }
  if (method !== "POST") {
    return json(405, { ok: false });
  }

  const secret = process.env.APP_SECRET || "";
  const auth = header(event.headers, "X-App-Secret");
  if (!secret || auth !== secret) {
    return json(401, { ok: false });
  }

  try {
    const job = readJob(readBody(event));
    if (!job) {
      return json(400, { ok: false });
    }
    if (job.action === "vk_token") {
      const token = process.env.VK_TOKEN || "";
      if (!token) {
        return json(502, { ok: false });
      }
      return json(200, { ok: true, token });
    }
    return json(400, { ok: false });
  } catch (error) {
    return json(502, { ok: false });
  }
};
