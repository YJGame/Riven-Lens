package com.yjgame.rivenlens

import com.yjgame.rivenlens.core.ArbitrationClient
import com.yjgame.rivenlens.core.BuildOptimizer
import com.yjgame.rivenlens.core.OcrTextBox
import com.yjgame.rivenlens.core.PrimePriceMatcher
import com.yjgame.rivenlens.core.RivenEvaluator
import com.yjgame.rivenlens.core.RivenStatInput
import com.yjgame.rivenlens.core.WmOrdersClient
import com.yjgame.rivenlens.core.WorldStateClient
import com.yjgame.rivenlens.data.AssetDataStore
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.BeforeClass
import org.junit.Test
import java.io.File

class CoreEnginesTest {

    companion object {
        private lateinit var store: AssetDataStore

        @JvmStatic
        @BeforeClass
        fun setupStore() {
            val candidates = listOf(
                File("src/main/assets/data"),
                File("app/src/main/assets/data"),
                File("d:/Antigravity/android/app/src/main/assets/data")
            )
            val dir = candidates.first { it.isDirectory }
            store = AssetDataStore.loadFromDirectory(dir)
        }
    }

    @Test
    fun testAssetDataStoreLoadsAllDictionaries() {
        assertTrue("Expected weapons > 300", store.weapons.size > 300)
        assertTrue("Expected attributes > 20", store.attributes.size > 20)
        assertTrue("Expected prime prices > 200", store.primePrices.size > 200)
        assertTrue("Expected WM items > 3000", store.wmItems.size > 3000)
        assertEquals("Expected 88 arbitration nodes", 88, store.arbitrationNodes.size)
        assertTrue("Expected optimizer rifle mods", (store.optimizerMods["rifle"]?.size ?: 0) >= 10)
    }

    @Test
    fun testRivenEvaluatorRankScalingAndOcrParser() {
        val evaluator = RivenEvaluator(store)
        val torid = evaluator.findWeapon("托里德")
        assertNotNull("Should find 托里德", torid)

        val stats = listOf(
            RivenStatInput("critical_chance", "暴击几率", 190.0, false),
            RivenStatInput("critical_damage", "暴击伤害", 150.0, false),
            RivenStatInput("multishot", "多重射击", 110.0, false),
            RivenStatInput("zoom", "变焦", -55.0, true)
        )
        val evalR8 = evaluator.evaluate(torid!!, stats, rank = 8)
        val evalR0 = evaluator.evaluate(torid, stats, rank = 0)
        assertEquals("3p1n", evalR8.comboKey)
        assertEquals(8, evalR8.rank)
        assertEquals(0, evalR0.rank)
        assertTrue("Rank 0 max should be 1/9 of Rank 8 max",
            kotlin.math.abs(evalR0.statResults[0].maxVal * 9.0 - evalR8.statResults[0].maxVal) < 0.05)

        val ocrLines = listOf(
            "18",
            "托里德 Visi-critacan",
            "+185.4% 暴击几率",
            "+142.1% 暴击伤害",
            "-48.2% 变焦"
        )
        val parsed = evaluator.parseRivenOcrLines(ocrLines)
        assertEquals("托里德", parsed.weaponName)
        assertEquals(8, parsed.rank)
        assertEquals(3, parsed.stats.size)
        assertTrue(parsed.stats.last().isNegative)
    }

    @Test
    fun testBallisticaPrimeWrappedMergeAndOrphanGuard() {
        val matcher = PrimePriceMatcher(store)

        // Orphan prefix guard: standalone "Prime 上弓臂" and "Prime 枪机" must NOT fuzzy-match
        assertFalse(matcher.lookupSingle("Prime 上弓臂").matched)
        assertFalse(matcher.lookupSingle("Prime 枪机").matched)

        // Wrapped 2-line inventory grid boxes for Ballistica Prime
        val boxes = listOf(
            OcrTextBox("布里斯提卡", 50f, 300f, 190f, 330f),
            OcrTextBox("Prime 上弓臂", 40f, 334f, 200f, 364f),
            OcrTextBox("布里斯提卡", 260f, 300f, 400f, 330f),
            OcrTextBox("Prime 下弓臂", 250f, 334f, 410f, 364f),
            OcrTextBox("布里斯提卡", 470f, 300f, 610f, 330f),
            OcrTextBox("Prime 弓弦", 460f, 334f, 620f, 364f),
            OcrTextBox("布里斯提卡", 680f, 300f, 820f, 330f),
            OcrTextBox("Prime 枪机", 670f, 334f, 830f, 364f)
        )
        val matches = matcher.matchBoxes(boxes)
        assertEquals(4, matches.size)
        val names = matches.mapNotNull { it.item?.zhName }.toSet()
        assertTrue(names.contains("布里斯提卡 Prime 上弓臂"))
        assertTrue(names.contains("布里斯提卡 Prime 下弓臂"))
        assertTrue(names.contains("布里斯提卡 Prime 弓弦"))
        assertTrue(names.contains("布里斯提卡 Prime 枪机"))
    }

    @Test
    fun testBuildOptimizerAndWfsimShareUrl() {
        val evaluator = RivenEvaluator(store)
        val optimizer = BuildOptimizer(store)
        val torid = evaluator.findWeapon("托里德")!!
        val stats = listOf(
            RivenStatInput("critical_chance", "暴击几率", 190.0, false),
            RivenStatInput("critical_damage", "暴击伤害", 150.0, false)
        )
        val rec = optimizer.optimize(torid, stats, valenceBonus = 0.0)
        assertEquals(7, rec.selectedMods.size)
        assertNotNull(rec.selectedArcane)
        assertTrue(rec.estimatedDpsMultiplier > 1.0)
        assertTrue(rec.wfsimShareUrl.startsWith("https://wfsim.app/weapons/torid?b=1"))
    }

    @Test
    fun testArbitrationScheduleParsing() {
        val client = ArbitrationClient(store)
        val sample = """
            1700000000,SolNode123
            1700003600,SolNode42
            1700007200,SolNode100
        """.trimIndent()
        val slots = client.parseScheduleText(sample, referenceEpochSec = 1700004000, hoursAhead = 5)
        assertEquals(2, slots.size)
        assertEquals("SolNode42", slots[0].nodeCode)
        assertEquals("SolNode100", slots[1].nodeCode)
    }

    @Test
    fun testWorldStateParsingAndCountdown() {
        assertEquals("01:01:01", WorldStateClient.formatCountdown(3661))
        assertEquals("1天 00:00:00", WorldStateClient.formatCountdown(86400))

        val sampleJson = """
            {
              "cetusCycle": {"isDay": false, "expiry": "2026-12-06T12:00:00Z"},
              "fissures": [
                {"id": "f1", "node": "E Prime (Earth)", "missionType": "Extermination", "tier": "Lith", "tierNum": 1, "enemy": "Grineer", "isHard": true, "isStorm": false, "expired": false, "expiry": "2026-12-06T12:30:00Z"}
              ]
            }
        """.trimIndent()
        val snap = WorldStateClient.parseWarframeStatJson(sampleJson, nowSec = 1796550000L)
        assertEquals(1, snap.cycles.size)
        assertTrue(snap.cycles[0].isHighlight)
        assertEquals(1, snap.fissures.size)
        assertEquals("古纪", snap.fissures[0].tier)
        assertEquals("歼灭", snap.fissures[0].missionType)
        assertTrue(snap.fissures[0].isSteelPath)
    }

    @Test
    fun testWmOrdersV2ParsingAndTop10() {
        val client = WmOrdersClient(store)
        val topJson = """
            {
              "data": [
                {"type": "sell", "platinum": 15, "rank": 0, "user": {"status": "ingame"}},
                {"type": "sell", "platinum": 10, "rank": 0, "user": {"status": "ingame"}},
                {"type": "sell", "platinum": 5, "rank": 0, "user": {"status": "offline"}},
                {"type": "sell", "platinum": 20, "rank": 3, "user": {"status": "ingame"}},
                {"type": "buy", "platinum": 8, "rank": 0, "user": {"status": "ingame"}}
              ]
            }
        """.trimIndent()
        val summary = client.parseTop10V2(topJson, orderType = "sell", modRank = 0)
        assertNotNull(summary)
        assertEquals(10, summary!!.minPrice)
        assertEquals(15, summary.maxPrice)
        assertEquals(12.5, summary.avgPrice, 0.001)
        assertEquals(2, summary.sampleCount)
    }

    @Test
    fun testLineFallbackBallisticaAndDeterministicCycles() {
        val matcher = PrimePriceMatcher(store)
        val lineMatches = matcher.matchLines(
            listOf("布里斯提卡", "Prime 上弓臂", "布里斯提卡", "Prime 枪机", "Prime 弓弦")
        )
        val names = lineMatches.mapNotNull { it.item?.zhName }.toSet()
        assertEquals(2, names.size)
        assertTrue(names.contains("布里斯提卡 Prime 上弓臂"))
        assertTrue(names.contains("布里斯提卡 Prime 枪机"))

        val cycles = WorldStateClient.computeDeterministicCycles(1796550000L)
        assertEquals(2, cycles.size)
        assertTrue(WorldStateClient.currentWeeklyResetKey(1796550000L).startsWith("2026-W"))
    }

    @Test
    fun testWorldStateFullLocalizationCircuitArchimedeaCalendarEventsAlerts() {
        val sampleJson = """
            {
              "duviriCycle": {
                "state": "joy",
                "expiry": "2026-12-06T12:00:00Z",
                "choices": [
                  {"category": "normal", "choices": ["Excalibur", "Trinity", "Ember"]},
                  {"category": "hard", "choices": ["Torid", "Dual Toxocyst"]}
                ]
              },
              "archimedeas": [
                {
                  "typeKey": "CT_LAB",
                  "expiry": "2099-12-06T12:00:00Z",
                  "missions": [
                    {
                      "missionType": "Defense",
                      "deviation": {"key": "AcceleratedEnemies", "name": "Bold Venture", "description": "Fast"},
                      "risks": [{"key": "AntiMaterialWeapons", "name": "Commanding Culverins", "description": "5x", "isHard": true}]
                    }
                  ],
                  "personalModifiers": [
                    {"key": "AcceleratedEnemies", "name": "Bold Venture", "description": "Fast"}
                  ]
                }
              ],
              "calendar": {
                "season": "WINTER",
                "yearIteration": 1999,
                "days": [
                  {"date": "1999-01-01", "events": [{"type": "Big Prize!", "reward": "Orokin Catalyst Blueprint"}]}
                ]
              },
              "alerts": [
                {
                  "id": "a1",
                  "expired": false,
                  "expiry": "2099-12-06T12:00:00Z",
                  "mission": {
                    "description": "Gift From The Lotus",
                    "node": "E Prime (Earth)",
                    "type": "Extermination",
                    "faction": "Grineer",
                    "reward": {"asString": "Orokin Reactor"}
                  }
                }
              ],
              "events": [
                {
                  "id": "e1",
                  "expired": false,
                  "expiry": "2099-12-06T12:00:00Z",
                  "description": "Thermia Fractures",
                  "node": "Orb Vallis (Venus)",
                  "rewards": [{"asString": "Opticor Vandal"}]
                }
              ]
            }
        """.trimIndent()
        val snap = WorldStateClient.parseWarframeStatJson(sampleJson, nowSec = 1796550000L, zh = store.worldStateZh, archDict = store.archimedeaDict)
        assertNotNull(snap.circuit)
        assertEquals(3, snap.circuit!!.normalFrames.size)
        assertEquals(2, snap.circuit!!.steelPathIncarnons.size)
        assertTrue(snap.circuit!!.steelPathIncarnons.any { it.nameZh.contains("托里德") })

        assertEquals(1, snap.archimedeas.size)
        assertEquals("深层科研 · 解剖圣所", snap.archimedeas[0].titleZh)
        assertEquals("镜像防御", snap.archimedeas[0].stages[0].missionTypeZh)
        assertEquals("激进冒险", snap.archimedeas[0].stages[0].deviation?.nameZh)

        assertNotNull(snap.calendar)
        assertEquals(1, snap.calendar!!.days.size)
        assertEquals("catalyst.png", snap.calendar!!.days[0].events[0].iconAsset)

        assertEquals(1, snap.alerts.size)
        assertEquals("reactor.png", snap.alerts[0].iconAsset)
        assertTrue(snap.alerts[0].nodeZh.contains("地球"))

        assertEquals(1, snap.events.size)
        assertTrue(WorldStateClient.weeklyVendorChecklist.all { it.iconAsset.endsWith(".png") })
    }

    @Test
    fun testWeeklyVendors21ItemsAndWikiValenceRotations() {
        val nowSec = 1796550000L // 2026-12-06 UTC (Sunday)
        // 5 live Acrithis items -> 5 Iron Wake + (5 + 1) Acrithis + 10 other NPCs = 21 items
        val liveAcrithis = listOf(
            "Orokin Reactor",
            "Orokin Catalyst",
            "Forma",
            "Rifle Riven Mod",
            "10,000 Kuva"
        )
        val all21 = WorldStateClient.buildWeeklyVendorItems(
            teshinRewardZh = "暗影 Forma 蓝图",
            teshinCost = 150,
            acrithisItems = liveAcrithis,
            bird3ShardKey = "azure",
            nowSec = nowSec
        )
        assertEquals(21, all21.size)
        assertTrue(all21.all { it.iconAsset.endsWith(".png") && it.limitZh.startsWith("限 ") && it.costZh.isNotBlank() })
        assertTrue(all21.any { it.key == "bird3_shard" && it.itemZh == "蔚蓝执刑官源力石" && it.iconAsset == "shard_azure.png" })
        assertTrue(all21.any { it.key == "teshin_featured" && it.itemZh == "暗影 Forma 蓝图" && it.costZh == "150 钢铁精华" })
        assertTrue(all21.any { it.vendorKey == "melica" && it.vendorZh == "中枢梅利卡" })
        assertTrue(all21.any { it.vendorKey == "flare" && it.vendorZh == "弗莱尔" })
        assertTrue(all21.any { it.vendorKey == "nightcap" && it.vendorZh == "夜帽" })
        assertTrue(all21.any { it.vendorKey == "zorba" && it.vendorZh == "见习生佐巴" })
        assertTrue(all21.any { it.vendorKey == "hunhow" && it.vendorZh == "浑郝" })

        // Without live Acrithis -> 15 fixed items
        val fixed15 = WorldStateClient.buildWeeklyVendorItems(nowSec = nowSec)
        assertEquals(15, fixed15.size)

        // Next Monday reset countdown formatting
        val nextMon = WorldStateClient.computeNextWeeklyResetEpochSec(nowSec)
        assertTrue(nextMon > nowSec && (nextMon - nowSec) <= 7 * 86400L)
        assertEquals("2天 3时 4分", WorldStateClient.formatWeeklyResetCountdown(2 * 86400L + 3 * 3600L + 4 * 60L))

        // Wiki valence rows + Coda/Tenet rotation parsing
        val sampleWikiText = """
            <tr><td>{{Weapon|Coda Hema}}</td><td>{{D|Toxin}}</td><td>{{ValenceBonusPercentageColor|60}}</td></tr>
            <tr><td>{{Weapon|Tenet Grigori}}</td><td>{{D|Heat}}</td><td>{{ValenceBonusPercentageColor|54.5}}</td></tr>
        """.trimIndent()
        val rows = WorldStateClient.parseWikiValenceRows(sampleWikiText)
        assertEquals(2, rows.size)
        assertEquals("Coda Hema", rows[0].first)
        assertEquals(60.0, rows[0].third!!, 0.001)

        val (codaRot, tenetRot) = WorldStateClient.buildCodaAndTenetRotations(
            com.yjgame.rivenlens.core.WikiWeeklyExtras(codaRows = listOf(rows[0]), tenetRows = listOf(rows[1])),
            nowSec = nowSec
        )
        assertTrue(codaRot.hasLivePct)
        assertEquals("终幕·血肢", codaRot.weapons[0].weaponZh)
        assertEquals("毒素", codaRot.weapons[0].elementZh)
        assertTrue(tenetRot.hasLivePct)
        assertEquals("信条·格里高利", tenetRot.weapons[0].weaponZh)
        assertEquals(54.5, tenetRot.weapons[0].bonusPct!!, 0.001)
    }

    @Test
    fun testTop10SellersWhisperValenceGuardAndRivenOcrCleaning() {
        // 1. Top-10 sellers details & whisper command
        val client = WmOrdersClient(store)
        val topJson = """
            {
              "data": [
                {"type": "sell", "platinum": 25, "quantity": 2, "rank": 0, "user": {"status": "ingame", "ingameName": "SellerB"}},
                {"type": "sell", "platinum": 18, "quantity": 1, "rank": 0, "user": {"status": "ingame", "ingameName": "SellerA"}},
                {"type": "sell", "platinum": 5, "quantity": 1, "user": {"status": "offline", "ingameName": "OfflineUser"}}
              ]
            }
        """.trimIndent()
        val sum = client.parseTop10V2(topJson, "sell", null)
        assertNotNull(sum)
        assertEquals(2, sum!!.orders.size)
        assertEquals("SellerA", sum.orders[0].ingameName)
        assertEquals(18, sum.orders[0].platinum)
        assertEquals(1, sum.orders[0].quantity)
        assertEquals("SellerB", sum.orders[1].ingameName)
        assertEquals(2, sum.orders[1].quantity)
        assertEquals(
            """/w SellerA Hi! I want to buy: "Ballistica Prime Blueprint" for 18 platinum. (warframe.market)""",
            WmOrdersClient.buildWhisperCommand("SellerA", "Ballistica Prime Blueprint", 18)
        )

        // 2. Valence guard & supported weapons
        val opt = BuildOptimizer(store)
        val guandao = store.weapons["关刀"]
        assertNotNull(guandao)
        assertFalse(BuildOptimizer.supportsValence(guandao!!))
        val recNormal0 = opt.optimize(guandao, emptyList(), valenceBonus = 0.0)
        val recNormal60 = opt.optimize(guandao, emptyList(), valenceBonus = 0.6)
        assertEquals(recNormal0.estimatedDpsMultiplier, recNormal60.estimatedDpsMultiplier, 1e-6)

        val tenetWeapon = store.weapons.values.firstOrNull { BuildOptimizer.supportsValence(it) && opt.hasBaseStats(it) }
        assertNotNull(tenetWeapon)
        val recVal25 = opt.optimize(tenetWeapon!!, emptyList(), valenceBonus = 0.25)
        val recVal60 = opt.optimize(tenetWeapon, emptyList(), valenceBonus = 0.60)
        assertTrue(recVal60.estimatedDpsMultiplier > recVal25.estimatedDpsMultiplier)
        assertTrue(opt.supportedWeapons().size >= 300)

        // 3. Riven OCR cleaning: fullwidth punctuation, split lines, OCR typo aliases
        val eval = RivenEvaluator(store)
        val parsed = eval.parseRivenOcrLines(
            listOf(
                "托 里 德 Crita-visitis",
                "＋150。5％",
                "暴击率",
                "－45.2% 武器后座力",
                "18"
            )
        )
        assertEquals("托里德", parsed.weaponName)
        assertEquals(8, parsed.rank)
        assertEquals(2, parsed.stats.size)
        assertEquals("暴击几率", parsed.stats[0].zhName)
        assertEquals(150.5, parsed.stats[0].value, 0.01)
        assertEquals("武器后坐力", parsed.stats[1].zhName)
        assertFalse(parsed.stats[1].isNegative) // negative recoil is a positive buff
    }

    @Test
    fun testHindRiven3p1nWithSameLineDamageAndFactionMultiplier() {
        val eval = RivenEvaluator(store)
        // Case 1: Weapon + first stat on the same line, and 4th stat as faction multiplier x0.63
        val parsed = eval.parseRivenOcrLines(
            listOf(
                "18",
                "雌鹿 Sati-visicron +187.8% 伤害",
                "+105.2% 多重射击",
                "+172.4% 暴击几率",
                "x0.63 对 Grineer 的伤害"
            )
        )
        assertEquals("雌鹿", parsed.weaponName)
        assertEquals(8, parsed.rank)
        assertEquals(4, parsed.stats.size)
        assertEquals(3, parsed.stats.count { !it.isNegative })
        assertEquals(1, parsed.stats.count { it.isNegative })

        assertEquals("伤害", parsed.stats[0].zhName)
        assertEquals(187.8, parsed.stats[0].value, 0.01)
        assertFalse(parsed.stats[0].isNegative)

        assertEquals("多重射击", parsed.stats[1].zhName)
        assertEquals("暴击几率", parsed.stats[2].zhName)

        assertEquals("对 Grineer 伤害", parsed.stats[3].zhName)
        assertEquals(-37.0, parsed.stats[3].value, 0.01)
        assertTrue(parsed.stats[3].isNegative)

        val weapon = eval.findWeapon(parsed.weaponName!!)!!
        val res = eval.evaluate(weapon, parsed.stats, parsed.rank)
        assertEquals("3p1n", res.comboKey)
        assertEquals(4, res.statResults.size)

        // Case 2: Missing '+' on first stat + positive ×1.45 faction multiplier + '*' OCR misread
        val parsed2 = eval.parseRivenOcrLines(
            listOf(
                "雌鹿",
                "187.8% 伤害",
                "×1.45 对 Corpus 的伤害",
                "*0.72 Damage to Infested"
            )
        )
        assertEquals(3, parsed2.stats.size)
        assertEquals("伤害", parsed2.stats[0].zhName)
        assertEquals(187.8, parsed2.stats[0].value, 0.01)
        assertEquals("对 Corpus 伤害", parsed2.stats[1].zhName)
        assertEquals(45.0, parsed2.stats[1].value, 0.01)
        assertFalse(parsed2.stats[1].isNegative)
        assertEquals("对 Infested 伤害", parsed2.stats[2].zhName)
        assertEquals(-28.0, parsed2.stats[2].value, 0.01)
        assertTrue(parsed2.stats[2].isNegative)
    }

    @Test
    fun testFreezeCropOcrUpscaling() {
        // Small crop (< 1000px) -> upscaled 1.5x ~ 2.0x
        val (uW1, uH1) = com.yjgame.rivenlens.overlay.FloatingBubbleService.computeOcrUpscaledSize(400, 600)
        assertEquals(800, uW1)
        assertEquals(1200, uH1)

        // Medium crop (800x900) -> upscaled at least 1.5x (1200x1350)
        val (uW2, uH2) = com.yjgame.rivenlens.overlay.FloatingBubbleService.computeOcrUpscaledSize(800, 900)
        assertEquals(1200, uW2)
        assertEquals(1350, uH2)

        // Large crop (>= 1000px both sides) -> unchanged
        val (uW3, uH3) = com.yjgame.rivenlens.overlay.FloatingBubbleService.computeOcrUpscaledSize(1200, 1080)
        assertEquals(1200, uW3)
        assertEquals(1080, uH3)

        // Faction icon key mapping for Void Fissures
        assertEquals("grineer", WorldStateClient.resolveFactionIconKey("Grineer (克隆尼)"))
        assertEquals("corpus", WorldStateClient.resolveFactionIconKey("Corpus (科普斯)"))
        assertEquals("infested", WorldStateClient.resolveFactionIconKey("Infested (感染者)"))
        assertEquals("orokin", WorldStateClient.resolveFactionIconKey("堕落者"))
        assertEquals("murmur", WorldStateClient.resolveFactionIconKey("低语者"))
        assertEquals("crossfire", WorldStateClient.resolveFactionIconKey("交火"))
        assertNull(WorldStateClient.resolveFactionIconKey("UnknownFaction"))
    }
}
