-- Keep pandoc from reading local files or fetching URLs while building Word files.
-- Model-written Markdown could otherwise embed e.g. ![](/proc/self/environ).
-- Images become their alt text; raw HTML/OpenXML passthrough is dropped.
function Image(el)
  return el.caption
end

function RawInline(el)
  return {}
end

function RawBlock(el)
  return {}
end
