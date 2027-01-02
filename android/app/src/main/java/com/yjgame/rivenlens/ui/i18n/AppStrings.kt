package com.yjgame.rivenlens.ui.i18n

import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue

enum class AppLang(val code: String, val label: String) {
    ZH_CN("zh_CN", "简中"),
    ZH_TW("zh_TW", "繁中"),
    EN_US("en_US", "EN")
}

var ActiveAppLang by mutableStateOf(AppLang.ZH_CN)

fun setAppLanguage(code: String) {
    ActiveAppLang = AppLang.entries.firstOrNull { it.code.equals(code, ignoreCase = true) }
        ?: AppLang.ZH_CN
}

fun tr(zhCn: String, en: String, zhTw: String = zhCn): String = when (ActiveAppLang) {
    AppLang.EN_US -> en
    AppLang.ZH_TW -> if (zhTw != zhCn) zhTw else toTraditionalZh(zhCn)
    AppLang.ZH_CN -> zhCn
}

fun isEnglish(): Boolean = ActiveAppLang == AppLang.EN_US

fun pickLang(zh: String, en: String): String =
    if (ActiveAppLang == AppLang.EN_US) en.ifBlank { zh } else zh.ifBlank { en }

private val S2T_CHAR_MAP: Map<Char, Char> = mapOf(
    '镜' to '鏡',
    '挂' to '掛',
    '单' to '單',
    '价' to '價',
    '装' to '裝',
    '识' to '識',
    '图' to '圖',
    '设' to '設',
    '观' to '觀',
    '体' to '體',
    '题' to '題',
    '语' to '語',
    '简' to '簡',
    '开' to '開',
    '筛' to '篩',
    '选' to '選',
    '总' to '總',
    '览' to '覽',
    '缝' to '縫',
    '兑' to '兌',
    '换' to '換',
    '虚' to '虛',
    '词' to '詞',
    '条' to '條',
    '优' to '優',
    '愿' to '願',
    '后' to '後',
    '台' to '臺',
    '数' to '數',
    '据' to '據',
    '导' to '導',
    '复' to '復',
    '制' to '製',
    '确' to '確',
    '认' to '認',
    '关' to '關',
    '闭' to '閉',
    '启' to '啟',
    '权' to '權',
    '悬' to '懸',
    '册' to '冊',
    '标' to '標',
    '准' to '準',
    '纸' to '紙',
    '奥' to '奧',
    '罗' to '羅',
    '赛' to '賽',
    '绯' to '緋',
    '红' to '紅',
    '级' to '級',
    '仅' to '僅',
    '见' to '見',
    '战' to '戰',
    '遗' to '遺',
    '仓' to '倉',
    '库' to '庫',
    '历' to '歷',
    '检' to '檢',
    '测' to '測',
    '试' to '試',
    '发' to '發',
    '击' to '擊',
    '伤' to '傷',
    '触' to '觸',
    '弹' to '彈',
    '药' to '藥',
    '进' to '進',
    '阶' to '階',
    '灵' to '靈',
    '专' to '專',
    '属' to '屬',
    '强' to '強',
    '奖' to '獎',
    '励' to '勵',
    '钢' to '鋼',
    '铁' to '鐵',
    '报' to '報',
    '袭' to '襲',
    '执' to '執',
    '猎' to '獵',
    '杀' to '殺',
    '记' to '記',
    '录' to '錄',
    '备' to '備',
    '注' to '註',
    '删' to '刪',
    '预' to '預',
    '实' to '實',
    '时' to '時',
    '缩' to '縮',
    '类' to '類',
    '别' to '別',
    '热' to '熱',
    '点' to '點',
    '资' to '資',
    '处' to '處',
    '赋' to '賦',
    '说' to '說',
    '与' to '與',
    '为' to '為',
    '无' to '無',
    '长' to '長',
    '错' to '錯',
    '误' to '誤',
    '败' to '敗',
    '链' to '鏈',
    '网' to '網',
    '络' to '絡',
    '线' to '線',
    '离' to '離',
    '远' to '遠',
    '载' to '載'
)

private fun toTraditionalZh(src: String): String {
    if (src.isEmpty()) return src
    val sb = StringBuilder(src.length)
    for (ch in src) {
        sb.append(S2T_CHAR_MAP[ch] ?: ch)
    }
    return sb.toString()
}
