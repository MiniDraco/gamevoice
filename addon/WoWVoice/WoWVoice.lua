-- WoWVoice: export exact quest/gossip text + NPC demographics for external voice-over.
-- Real-time bridge = a fixed high-contrast on-screen "data-plate" the external app OCRs.
-- (WoW addons can't do file/socket IO in real time; SavedVariables only flush on reload,
--  so we also log there for offline profile building.)

local PREFIX = "@@WV"
local seq = 0

WoWVoiceLog = WoWVoiceLog or {}

-- Data-plate frame: full-width strip at the bottom, white text on solid black.
local plate = CreateFrame("Frame", "WoWVoicePlate", UIParent)
plate:SetPoint("TOP", UIParent, "TOP", 0, 0)  -- top-center: clear of action bars/chat
plate:SetWidth(1200)
plate:SetHeight(150)
plate:SetFrameStrata("TOOLTIP")
-- Detection marker: frame the plate in pure magenta (255,0,255) -- a color that never
-- appears in the WoW world/UI -- so the bridge can lock onto the plate's exact bounds at
-- ANY resolution / UI-scale / position. The real black text background is inset inside it.
-- SetColorTexture is 7.0+; old clients (3.3.5a etc.) use SetTexture(r,g,b,a).
local border = plate:CreateTexture(nil, "BACKGROUND")
border:SetAllPoints()
if border.SetColorTexture then border:SetColorTexture(1, 0, 1, 1) else border:SetTexture(1, 0, 1, 1) end
local bg = plate:CreateTexture(nil, "BORDER")
bg:SetPoint("TOPLEFT", 6, -6)
bg:SetPoint("BOTTOMRIGHT", -6, 6)
if bg.SetColorTexture then bg:SetColorTexture(0, 0, 0, 1) else bg:SetTexture(0, 0, 0, 1) end
local fs = plate:CreateFontString(nil, "OVERLAY", "GameFontNormal")
fs:SetPoint("TOPLEFT", 12, -12)
fs:SetWidth(1176)        -- fixed width => text wraps; height grows with content
fs:SetJustifyH("LEFT")
fs:SetJustifyV("TOP")
fs:SetTextColor(1, 1, 1, 1)
-- Wider, larger font => OCR keeps word spaces. (ARIALN is *narrow* and merges words.)
-- TODO: bundle a clean OCR font (e.g. DejaVuSansMono.ttf) in the addon for best results.
fs:SetFont("Fonts\\FRIZQT__.TTF", 22, "")
plate:Hide()

local function npcMeta()
    local unit = UnitExists("npc") and "npc" or "target"
    local name = UnitName(unit) or "Unknown"
    local sexId = UnitSex(unit)
    local sex = (sexId == 2 and "male") or (sexId == 3 and "female") or "unknown"
    local race = UnitRace(unit) or "unknown"
    local ctype = UnitCreatureType(unit) or "unknown"
    return name, sex, race, ctype
end

-- WoW wraps text; collapse to single-spaced for a compact, OCR-friendly block.
local function clean(s)
    if not s then return "" end
    s = s:gsub("|c%x%x%x%x%x%x%x%x", ""):gsub("|r", "")  -- strip color codes
    s = s:gsub("%s+", " "):gsub("^%s+", ""):gsub("%s+$", "")
    return s
end

local function emit(text)
    text = clean(text)
    if text == "" then return end
    local name, sex, race, ctype = npcMeta()
    seq = seq + 1
    -- One field per line: OCR returns per-line boxes, so the bridge parses cleanly.
    -- Avoid |,=,@ which OCR misreads. Everything after the TEXT marker is the body.
    local lines = {
        "WVOICE " .. seq,
        "SEX " .. sex,
        "RACE " .. race,
        "CTYPE " .. ctype,
        "NAME " .. name,
        "TEXT",
        text,
        "WVEND",   -- sentinel: bridge stops reading the body here (keeps game UI out)
    }
    fs:SetText(table.concat(lines, "\n"))
    -- Grow the plate to fit the wrapped text so nothing gets clipped (was fixed 150px).
    -- +24 covers the 12px top inset + bottom inset so the magenta frame fully closes.
    plate:SetHeight(fs:GetStringHeight() + 24)
    plate:Show()
    table.insert(WoWVoiceLog, {
        seq = seq, name = name, sex = sex, race = race, ctype = ctype,
        text = text, t = time(),
    })
end

local gossipText = function()
    if C_GossipInfo and C_GossipInfo.GetText then return C_GossipInfo.GetText() end
    return GetGossipText and GetGossipText() or nil
end

local handlers = {
    QUEST_DETAIL = function() emit(GetQuestText()) end,
    QUEST_PROGRESS = function() emit(GetProgressText()) end,
    QUEST_COMPLETE = function() emit(GetRewardText()) end,
    QUEST_GREETING = function() emit(GetGreetingText()) end,
    GOSSIP_SHOW = function() emit(gossipText()) end,
}

local hideEvents = {
    QUEST_FINISHED = true, GOSSIP_CLOSED = true, QUEST_DETAIL_CLOSED = true,
}

local ev = CreateFrame("Frame")
for e in pairs(handlers) do ev:RegisterEvent(e) end
for e in pairs(hideEvents) do ev:RegisterEvent(e) end
ev:SetScript("OnEvent", function(_, event)
    if handlers[event] then
        handlers[event]()
    elseif hideEvents[event] then
        plate:Hide()
    end
end)

SLASH_WOWVOICE1 = "/wv"
SlashCmdList["WOWVOICE"] = function(msg)
    if msg == "wipe" then
        WoWVoiceLog = {}
        print("WoWVoice: log wiped")
    elseif plate:IsShown() then
        plate:Hide()
    else
        emit("WoWVoice test line. The data-plate is visible to the bridge.")
    end
end

print("WoWVoice loaded. /wv to toggle a test plate, /wv wipe to clear the log.")
