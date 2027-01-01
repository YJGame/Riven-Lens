package com.yjgame.rivenlens.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.ui.i18n.ActiveAppLang
import com.yjgame.rivenlens.ui.i18n.AppLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import org.json.JSONArray
import org.json.JSONObject

private data class TemplatePanelStats(
    val strength: String,
    val duration: String,
    val efficiency: String,
    val range: String
)

private data class ExaltedWeaponBuild(
    val nameZh: String,
    val nameEn: String,
    val arcane: String,
    val exilus: String,
    val mods: List<String>,
    val notesZh: String,
    val notesEn: String
)

private data class BuildTemplateItem(
    val id: String,
    val category: String, // "frame", "companion", "other"
    val subjectZh: String,
    val subjectEn: String,
    val titleZh: String,
    val titleEn: String,
    val author: String,
    val updatedAt: String,
    val panelStats: TemplatePanelStats?,
    val helminthZh: String,
    val helminthEn: String,
    val archonShards: List<String>,
    val aura: String,
    val exilus: String,
    val arcanes: List<String>,
    val mods: List<String>,
    val exaltedWeapon: ExaltedWeaponBuild?,
    val notesZh: String,
    val notesEn: String,
    val searchBlob: String
)

private data class ModDropSourceInfo(
    val labelZh: String,
    val labelEn: String,
    val chance: Double
)

private data class ModLookupInfo(
    val nameZh: String,
    val nameEn: String,
    val type: String,
    val polarity: String,
    val rarity: String,
    val drain: Int?,
    val statsZh: String,
    val statsEn: String,
    val sources: List<ModDropSourceInfo>
)

@OptIn(ExperimentalLayoutApi::class)
@Composable
fun FrameTemplatesSubTab(isCompactHeight: Boolean = false) {
    val context = LocalContext.current
    val isEn = ActiveAppLang == AppLang.EN_US
    val cardPadV = if (isCompactHeight) 8.dp else 10.dp

    val templates = remember {
        runCatching {
            val raw = AssetDataStore.getInstance(context).loadFrameTemplatesJson()
            parseAllTemplates(raw)
        }.getOrElse { emptyList() }
    }

    val modLookupMap = remember {
        runCatching {
            val store = AssetDataStore.getInstance(context)
            buildModLookupMap(store.loadModStatsJson(), store.loadModsWikiJson())
        }.getOrElse { emptyMap() }
    }

    var selectedCategory by remember { mutableStateOf("frame") }
    var query by remember { mutableStateOf("") }
    var expandedIds by remember { mutableStateOf<Set<String>>(emptySet()) }
    var selectedModDialog by remember { mutableStateOf<Pair<String, ModLookupInfo?>?>(null) }

    val categories = listOf(
        "frame" to tr("战甲", "Warframes"),
        "companion" to tr("同伴", "Companions"),
        "other" to tr("武器/指挥官", "Weapons / Op")
    )

    val filtered = remember(templates, selectedCategory, query) {
        val q = query.trim().lowercase()
        templates.filter { item ->
            item.category == selectedCategory &&
                (q.isEmpty() || item.searchBlob.contains(q))
        }
    }

    selectedModDialog?.let { (modLabel, info) ->
        AlertDialog(
            onDismissRequest = { selectedModDialog = null },
            containerColor = SurfaceCard,
            titleContentColor = OrokinGold,
            textContentColor = TextPrimary,
            title = {
                Text(
                    text = if (info != null) {
                        if (isEn) info.nameEn.ifBlank { modLabel } else info.nameZh.ifBlank { modLabel }
                    } else modLabel,
                    fontWeight = FontWeight.Bold
                )
            },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    if (info == null) {
                        Text(
                            tr("未在本地 Mod 词典中找到详细数值（可能是特殊组合/赋能名称）。", "No detailed entry found in local Mod dictionary."),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                    } else {
                        if (info.nameEn.isNotBlank() && info.nameZh.isNotBlank()) {
                            Text(
                                if (isEn) info.nameZh else info.nameEn,
                                style = MaterialTheme.typography.bodySmall,
                                color = TextSecondary
                            )
                        }
                        val meta = buildList {
                            if (info.polarity.isNotBlank()) add("${tr("极性", "Polarity")}: ${info.polarity}")
                            if (info.drain != null && info.drain > 0) add("${tr("容量", "Drain")}: ${info.drain}")
                            if (info.type.isNotBlank()) add(info.type)
                            if (info.rarity.isNotBlank()) add(info.rarity)
                        }.joinToString(" · ")
                        if (meta.isNotBlank()) {
                            Text(meta, style = MaterialTheme.typography.labelMedium, color = VoidCyan)
                        }
                        val statsText = if (isEn) info.statsEn.ifBlank { info.statsZh } else info.statsZh.ifBlank { info.statsEn }
                        if (statsText.isNotBlank()) {
                            HorizontalDivider(color = BorderInk.copy(alpha = 0.35f), thickness = 1.dp)
                            Text(tr("满级属性", "Max-Rank Stats"), style = MaterialTheme.typography.labelMedium, color = OrokinGold, fontWeight = FontWeight.Bold)
                            Text(statsText, style = MaterialTheme.typography.bodySmall, color = TextPrimary)
                        }
                        if (info.sources.isNotEmpty()) {
                            HorizontalDivider(color = BorderInk.copy(alpha = 0.35f), thickness = 1.dp)
                            Text(tr("主要获取途径", "Top Drop Sources"), style = MaterialTheme.typography.labelMedium, color = EmeraldOk, fontWeight = FontWeight.Bold)
                            info.sources.take(5).forEach { src ->
                                val srcLabel = if (isEn) src.labelEn.ifBlank { src.labelZh } else src.labelZh.ifBlank { src.labelEn }
                                val chanceStr = if (src.chance > 0.0) " (${"%.2f".format(src.chance).trimEnd('0').trimEnd('.')}%)" else ""
                                Text("• $srcLabel$chanceStr", style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                        }
                    }
                }
            },
            confirmButton = {
                TextButton(onClick = { selectedModDialog = null }) {
                    Text(tr("关闭", "Close"), color = OrokinGold, fontWeight = FontWeight.Bold)
                }
            }
        )
    }

    Column(Modifier.fillMaxSize()) {
        if (!isCompactHeight) {
            val activeCatLabel = categories.firstOrNull { it.first == selectedCategory }?.second ?: ""
            Text(
                "${tr("配卡库", "Templates")} · $activeCatLabel (${filtered.size}/${templates.size})",
                style = MaterialTheme.typography.labelSmall,
                color = TextSecondary,
                maxLines = 1,
                softWrap = false,
                overflow = TextOverflow.Ellipsis,
                modifier = Modifier.padding(bottom = 4.dp)
            )
        }

        LazyColumn(
            modifier = Modifier.weight(1f).fillMaxWidth(),
            verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp)
        ) {
            if (isCompactHeight) {
                item {
                    Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                        OutlinedTextField(
                            value = query,
                            onValueChange = { query = it },
                            placeholder = { Text(tr("搜索战甲/同伴/流派名/作者/Mod...", "Search frame, build, author, mod...")) },
                            singleLine = true,
                            modifier = Modifier.fillMaxWidth()
                        )
                        Row(
                            modifier = Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()),
                            horizontalArrangement = Arrangement.spacedBy(6.dp)
                        ) {
                            categories.forEach { (key, label) ->
                                val selected = selectedCategory == key
                                FilterChip(
                                    selected = selected,
                                    onClick = { selectedCategory = key },
                                    modifier = Modifier.heightIn(min = 30.dp),
                                    colors = FilterChipDefaults.filterChipColors(
                                        selectedContainerColor = OrokinGold,
                                        selectedLabelColor = OnAccentText,
                                        containerColor = SurfaceElevated,
                                        labelColor = TextPrimary
                                    ),
                                    border = FilterChipDefaults.filterChipBorder(
                                        enabled = true,
                                        selected = selected,
                                        borderColor = BorderInk,
                                        selectedBorderColor = BorderInk
                                    ),
                                    label = { Text(label, style = MaterialTheme.typography.labelMedium, maxLines = 1, softWrap = false) }
                                )
                            }
                        }
                    }
                }
            }

            if (filtered.isEmpty()) {
                item {
                    Card(
                        colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                        border = BorderStroke(1.dp, BorderInk)
                    ) {
                        Text(
                            tr("未找到匹配的配卡方案", "No matching build templates found"),
                            style = MaterialTheme.typography.bodyMedium,
                            color = TextSecondary,
                            modifier = Modifier.fillMaxWidth().padding(14.dp)
                        )
                    }
                }
            }

            items(filtered, key = { it.id }) { tpl ->
                val expanded = tpl.id in expandedIds
                Card(
                    colors = CardDefaults.cardColors(containerColor = SurfaceCard),
                    border = BorderStroke(1.dp, BorderInk)
                ) {
                    Column(
                        modifier = Modifier.fillMaxWidth().padding(horizontal = 10.dp, vertical = cardPadV),
                        verticalArrangement = Arrangement.spacedBy(6.dp)
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .clickable {
                                    expandedIds = if (expanded) expandedIds - tpl.id else expandedIds + tpl.id
                                },
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically
                        ) {
                            Column(Modifier.weight(1f)) {
                                val headTitle = buildString {
                                    val subj = if (isEn) tpl.subjectEn.ifBlank { tpl.subjectZh } else tpl.subjectZh.ifBlank { tpl.subjectEn }
                                    val name = if (isEn) tpl.titleEn.ifBlank { tpl.titleZh } else tpl.titleZh.ifBlank { tpl.titleEn }
                                    if (subj.isNotBlank() && subj != name) {
                                        append(subj)
                                        append(" · ")
                                    }
                                    append(name)
                                }
                                Text(
                                    headTitle,
                                    fontWeight = FontWeight.Bold,
                                    color = OrokinGold,
                                    maxLines = 2,
                                    overflow = TextOverflow.Ellipsis
                                )
                                val meta = listOfNotNull(
                                    tpl.author.takeIf { it.isNotBlank() }?.let { "${tr("作者", "By")}: $it" },
                                    tpl.updatedAt.takeIf { it.isNotBlank() }
                                ).joinToString(" · ")
                                if (meta.isNotBlank()) {
                                    Text(meta, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                                }
                            }
                            Spacer(Modifier.width(6.dp))
                            Text(
                                if (expanded) tr("[▼ 收起]", "[▼ Hide]") else tr("[▶ 展开]", "[▶ Open]"),
                                style = MaterialTheme.typography.labelSmall,
                                color = VoidCyan,
                                fontWeight = FontWeight.Bold,
                                maxLines = 1,
                                softWrap = false
                            )
                        }

                        if (expanded) {
                            HorizontalDivider(color = BorderInk.copy(alpha = 0.35f), thickness = 1.dp)

                            tpl.panelStats?.let { ps ->
                                Surface(
                                    color = SurfaceElevated,
                                    shape = RoundedCornerShape(8.dp),
                                    border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.5f)),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Row(
                                        modifier = Modifier.fillMaxWidth().padding(horizontal = 8.dp, vertical = 6.dp),
                                        horizontalArrangement = Arrangement.SpaceBetween
                                    ) {
                                        StatCell(tr("强度", "STR"), ps.strength, Modifier.weight(1f))
                                        StatCell(tr("持续", "DUR"), ps.duration, Modifier.weight(1f))
                                        StatCell(tr("效率", "EFF"), ps.efficiency, Modifier.weight(1f))
                                        StatCell(tr("范围", "RNG"), ps.range, Modifier.weight(1f))
                                    }
                                }
                            }

                            val helminthText = if (isEn) tpl.helminthEn.ifBlank { tpl.helminthZh } else tpl.helminthZh.ifBlank { tpl.helminthEn }
                            if (helminthText.isNotBlank()) {
                                Text("${tr("大嘴移植", "Helminth")}: $helminthText", style = MaterialTheme.typography.bodySmall, color = PurpleRiven, fontWeight = FontWeight.SemiBold)
                            }
                            if (tpl.archonShards.isNotEmpty()) {
                                Text("${tr("执刑官源力石", "Archon Shards")}: ${tpl.archonShards.joinToString(" / ")}", style = MaterialTheme.typography.bodySmall, color = VoidCyan)
                            }
                            val slotMeta = buildList {
                                if (tpl.aura.isNotBlank()) add("${tr("光环", "Aura")}: ${tpl.aura}")
                                if (tpl.exilus.isNotBlank()) add("${tr("特殊功能", "Exilus")}: ${tpl.exilus}")
                                if (tpl.arcanes.isNotEmpty()) add("${tr("赋能", "Arcanes")}: ${tpl.arcanes.joinToString(" + ")}")
                            }
                            slotMeta.forEach { line ->
                                Text(line, style = MaterialTheme.typography.bodySmall, color = TextPrimary)
                            }

                            if (tpl.mods.isNotEmpty()) {
                                Text(
                                    tr("配置 Mod（点击查看数值与掉落）", "Mods (tap for stats & drops)"),
                                    style = MaterialTheme.typography.labelMedium,
                                    color = OrokinGold,
                                    fontWeight = FontWeight.Bold
                                )
                                FlowRow(
                                    modifier = Modifier.fillMaxWidth(),
                                    horizontalArrangement = Arrangement.spacedBy(6.dp),
                                    verticalArrangement = Arrangement.spacedBy(6.dp)
                                ) {
                                    tpl.mods.forEach { modName ->
                                        ModClickableChip(
                                            modName = modName,
                                            onClick = {
                                                selectedModDialog = modName to lookupMod(modName, modLookupMap)
                                            }
                                        )
                                    }
                                }
                            }

                            tpl.exaltedWeapon?.let { ex ->
                                Surface(
                                    color = SurfaceElevated,
                                    shape = RoundedCornerShape(8.dp),
                                    border = BorderStroke(1.dp, BorderInk.copy(alpha = 0.6f)),
                                    modifier = Modifier.fillMaxWidth()
                                ) {
                                    Column(Modifier.fillMaxWidth().padding(8.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                                        val exName = if (isEn) ex.nameEn.ifBlank { ex.nameZh } else ex.nameZh.ifBlank { ex.nameEn }
                                        Text("${tr("显赫武器", "Exalted")}: $exName", fontWeight = FontWeight.Bold, color = OrokinGold, style = MaterialTheme.typography.bodySmall)
                                        val exSlots = listOfNotNull(
                                            ex.arcane.takeIf { it.isNotBlank() }?.let { "${tr("赋能", "Arcane")}: $it" },
                                            ex.exilus.takeIf { it.isNotBlank() }?.let { "${tr("特殊功能", "Exilus")}: $it" }
                                        ).joinToString(" · ")
                                        if (exSlots.isNotBlank()) {
                                            Text(exSlots, style = MaterialTheme.typography.labelSmall, color = VoidCyan)
                                        }
                                        if (ex.mods.isNotEmpty()) {
                                            FlowRow(
                                                modifier = Modifier.fillMaxWidth(),
                                                horizontalArrangement = Arrangement.spacedBy(6.dp),
                                                verticalArrangement = Arrangement.spacedBy(6.dp)
                                            ) {
                                                ex.mods.forEach { mName ->
                                                    ModClickableChip(
                                                        modName = mName,
                                                        onClick = {
                                                            selectedModDialog = mName to lookupMod(mName, modLookupMap)
                                                        }
                                                    )
                                                }
                                            }
                                        }
                                        val exNotes = if (isEn) ex.notesEn.ifBlank { ex.notesZh } else ex.notesZh.ifBlank { ex.notesEn }
                                        if (exNotes.isNotBlank()) {
                                            Text(exNotes, style = MaterialTheme.typography.labelSmall, color = TextSecondary)
                                        }
                                    }
                                }
                            }

                            val notesText = if (isEn) tpl.notesEn.ifBlank { tpl.notesZh } else tpl.notesZh.ifBlank { tpl.notesEn }
                            if (notesText.isNotBlank()) {
                                Text(notesText, style = MaterialTheme.typography.bodySmall, color = TextSecondary)
                            }
                        }
                    }
                }
            }
        }

        if (!isCompactHeight) {
            Row(
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp).horizontalScroll(rememberScrollState()),
                horizontalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                categories.forEach { (key, label) ->
                    val selected = selectedCategory == key
                    FilterChip(
                        selected = selected,
                        onClick = { selectedCategory = key },
                        modifier = Modifier.heightIn(min = 32.dp),
                        colors = FilterChipDefaults.filterChipColors(
                            selectedContainerColor = OrokinGold,
                            selectedLabelColor = OnAccentText,
                            containerColor = SurfaceElevated,
                            labelColor = TextPrimary
                        ),
                        border = FilterChipDefaults.filterChipBorder(
                            enabled = true,
                            selected = selected,
                            borderColor = BorderInk,
                            selectedBorderColor = BorderInk
                        ),
                        label = { Text(label, style = MaterialTheme.typography.labelMedium, maxLines = 1, softWrap = false) }
                    )
                }
            }
            OutlinedTextField(
                value = query,
                onValueChange = { query = it },
                placeholder = { Text(tr("搜索战甲/同伴/流派名/作者/Mod...", "Search frame, build, author, mod...")) },
                singleLine = true,
                modifier = Modifier.fillMaxWidth().padding(top = 4.dp)
            )
        }
    }
}

@Composable
private fun StatCell(label: String, value: String, modifier: Modifier = Modifier) {
    Column(modifier = modifier, horizontalAlignment = Alignment.CenterHorizontally) {
        Text(label, style = MaterialTheme.typography.labelSmall, color = TextSecondary, maxLines = 1, softWrap = false)
        Text(value.ifBlank { "-" }, style = MaterialTheme.typography.bodySmall, color = OrokinGold, fontWeight = FontWeight.Bold, maxLines = 1, softWrap = false)
    }
}

@Composable
private fun ModClickableChip(modName: String, onClick: () -> Unit) {
    Surface(
        color = SurfaceElevated,
        shape = RoundedCornerShape(8.dp),
        border = BorderStroke(1.dp, BorderInk),
        modifier = Modifier.clickable(onClick = onClick)
    ) {
        Text(
            text = modName,
            style = MaterialTheme.typography.labelMedium,
            color = TextPrimary,
            maxLines = 1,
            softWrap = false,
            overflow = TextOverflow.Ellipsis,
            modifier = Modifier.padding(horizontal = 8.dp, vertical = 5.dp)
        )
    }
}

private fun lookupMod(name: String, lookupMap: Map<String, ModLookupInfo>): ModLookupInfo? {
    val key = name.trim().lowercase()
    lookupMap[key]?.let { return it }
    val compact = key.replace(" ", "")
    return lookupMap[compact]
}

private fun buildModLookupMap(modStatsJson: String, modsWikiJson: String): Map<String, ModLookupInfo> {
    val statsByEn = HashMap<String, JSONObject>()
    if (modStatsJson.isNotBlank()) {
        val root = JSONObject(modStatsJson)
        val statsObj = root.optJSONObject("stats")
        if (statsObj != null) {
            val keys = statsObj.keys()
            while (keys.hasNext()) {
                val k = keys.next()
                statsObj.optJSONObject(k)?.let { statsByEn[k.trim().lowercase()] = it }
            }
        }
    }

    val result = HashMap<String, ModLookupInfo>()
    if (modsWikiJson.isNotBlank()) {
        val root = JSONObject(modsWikiJson)
        val arr = root.optJSONArray("mods") ?: JSONArray()
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            val en = o.optString("en", "").trim()
            val zh = o.optString("zh", "").trim()
            val statObj = statsByEn[en.lowercase()]
            val sources = mutableListOf<ModDropSourceInfo>()
            val srArr = o.optJSONArray("sr")
            if (srArr != null) {
                for (j in 0 until srArr.length()) {
                    val s = srArr.optJSONObject(j) ?: continue
                    sources.add(
                        ModDropSourceInfo(
                            labelZh = s.optString("zh", ""),
                            labelEn = s.optString("en", ""),
                            chance = s.optDouble("ch", 0.0)
                        )
                    )
                }
            }
            val info = ModLookupInfo(
                nameZh = zh,
                nameEn = en,
                type = o.optString("tp", ""),
                polarity = statObj?.optString("pol", "")?.ifBlank { o.optString("pol", "") } ?: o.optString("pol", ""),
                rarity = o.optString("rar", ""),
                drain = statObj?.let { if (it.has("drain")) it.optInt("drain") else null },
                statsZh = statObj?.optString("zh", "") ?: "",
                statsEn = statObj?.optString("en", "") ?: "",
                sources = sources
            )
            if (zh.isNotBlank()) {
                result[zh.lowercase()] = info
                result[zh.lowercase().replace(" ", "")] = info
            }
            if (en.isNotBlank()) {
                result[en.lowercase()] = info
                result[en.lowercase().replace(" ", "")] = info
            }
        }
    }
    return result
}

private fun parseAllTemplates(rawJson: String): List<BuildTemplateItem> {
    if (rawJson.isBlank()) return emptyList()
    val root = JSONObject(rawJson)
    val out = mutableListOf<BuildTemplateItem>()

    fun parseStrList(arr: JSONArray?): List<String> {
        if (arr == null) return emptyList()
        return (0 until arr.length()).mapNotNull { arr.optString(it, "").takeIf { s -> s.isNotBlank() } }
    }

    fun parsePanelStats(obj: JSONObject?): TemplatePanelStats? {
        if (obj == null) return null
        val s = obj.optString("strength", "")
        val d = obj.optString("duration", "")
        val e = obj.optString("efficiency", "")
        val r = obj.optString("range", "")
        if (s.isBlank() && d.isBlank() && e.isBlank() && r.isBlank()) return null
        return TemplatePanelStats(s, d, e, r)
    }

    fun parseExalted(obj: JSONObject?): ExaltedWeaponBuild? {
        if (obj == null) return null
        val nameZh = obj.optString("name", "")
        val nameEn = obj.optString("name_en", "")
        if (nameZh.isBlank() && nameEn.isBlank()) return null
        return ExaltedWeaponBuild(
            nameZh = nameZh,
            nameEn = nameEn,
            arcane = obj.optString("arcane", ""),
            exilus = obj.optString("exilus", ""),
            mods = parseStrList(obj.optJSONArray("mods")),
            notesZh = obj.optString("notes", ""),
            notesEn = obj.optString("notes_en", "")
        )
    }

    fun addFromArray(arr: JSONArray?, category: String, idPrefix: String) {
        if (arr == null) return
        for (i in 0 until arr.length()) {
            val o = arr.optJSONObject(i) ?: continue
            val id = "${idPrefix}_${o.optString("id", i.toString())}"
            val subjectZh = o.optString("frame_zh", "")
                .ifBlank { o.optString("necramech_zh", "") }
                .ifBlank { o.optString("trait", "") }
            val subjectEn = o.optString("frame", "")
                .ifBlank { o.optString("necramech", "") }
                .ifBlank { o.optString("trait_en", "") }
            val titleZh = o.optString("name", "")
            val titleEn = o.optString("name_en", "")
            val author = o.optString("source_author", "")
            val arcanes = buildList {
                addAll(parseStrList(o.optJSONArray("arcanes")))
                o.optString("arcane", "").takeIf { it.isNotBlank() }?.let { add(it) }
                addAll(parseStrList(o.optJSONArray("operator_arcanes")))
                addAll(parseStrList(o.optJSONArray("amp_arcanes")))
            }
            val mods = buildList {
                addAll(parseStrList(o.optJSONArray("mods")))
                addAll(parseStrList(o.optJSONArray("focus_mods")))
            }
            val notesZh = o.optString("notes", "")
            val notesEn = o.optString("notes_en", "")
            val blob = listOf(subjectZh, subjectEn, titleZh, titleEn, author, notesZh, notesEn, mods.joinToString(" "))
                .joinToString(" ").lowercase()
            out.add(
                BuildTemplateItem(
                    id = id,
                    category = category,
                    subjectZh = subjectZh,
                    subjectEn = subjectEn,
                    titleZh = titleZh,
                    titleEn = titleEn,
                    author = author,
                    updatedAt = o.optString("updated_at", ""),
                    panelStats = parsePanelStats(o.optJSONObject("panel_stats")),
                    helminthZh = o.optString("helminth", ""),
                    helminthEn = o.optString("helminth_en", ""),
                    archonShards = parseStrList(o.optJSONArray("archon_shards")),
                    aura = o.optString("aura", ""),
                    exilus = o.optString("exilus", ""),
                    arcanes = arcanes,
                    mods = mods,
                    exaltedWeapon = parseExalted(o.optJSONObject("exalted_weapon")),
                    notesZh = notesZh,
                    notesEn = notesEn,
                    searchBlob = blob
                )
            )
        }
    }

    addFromArray(root.optJSONArray("frame_templates"), "frame", "fr")
    addFromArray(root.optJSONArray("generic_archetypes"), "frame", "ga")
    addFromArray(root.optJSONArray("companion_templates"), "companion", "cp")
    addFromArray(root.optJSONArray("weapon_templates"), "other", "wp")
    addFromArray(root.optJSONArray("necramech_templates"), "other", "nm")
    addFromArray(root.optJSONArray("operator_templates"), "other", "op")
    return out
}
