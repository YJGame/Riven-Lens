package com.yjgame.rivenlens.ui.screens

import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.Clear
import androidx.compose.material.icons.filled.ContentCopy
import androidx.compose.material.icons.filled.DeleteOutline
import androidx.compose.material.icons.filled.Edit
import androidx.compose.material.icons.filled.FavoriteBorder
import androidx.compose.material.icons.filled.Search
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalClipboardManager
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextOverflow
import androidx.compose.ui.unit.dp
import com.yjgame.rivenlens.data.WishlistItem
import com.yjgame.rivenlens.data.WishlistStore
import com.yjgame.rivenlens.ui.i18n.ActiveAppLang
import com.yjgame.rivenlens.ui.i18n.AppLang
import com.yjgame.rivenlens.ui.i18n.tr
import com.yjgame.rivenlens.ui.theme.*
import kotlinx.coroutines.delay

@Composable
fun WishlistSubTab(
    isCompactHeight: Boolean,
    onJumpToPriceSearch: (String) -> Unit = {}
) {
    val context = LocalContext.current
    val clipboard = LocalClipboardManager.current
    val wishlistStore = remember(context) { WishlistStore.getInstance(context) }
    val items by wishlistStore.items.collectAsState()

    var selectedCategory by remember { mutableStateOf("ALL") }
    var searchQuery by remember { mutableStateOf("") }
    var editingItem by remember { mutableStateOf<WishlistItem?>(null) }
    var platInputText by remember { mutableStateOf("") }
    var copiedId by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(copiedId) {
        if (copiedId != null) {
            delay(1500L)
            copiedId = null
        }
    }

    val isEn = ActiveAppLang == AppLang.EN_US
    val chipMinHeight = if (isCompactHeight) 30.dp else 32.dp
    val cardVertPad = if (isCompactHeight) 8.dp else 10.dp

    val categories = remember(items) {
        val present = items.map { it.category.ifBlank { "其他" } }.distinct()
        listOf("ALL") + present
    }

    LaunchedEffect(categories) {
        if (selectedCategory != "ALL" && selectedCategory !in categories) {
            selectedCategory = "ALL"
        }
    }

    val q = searchQuery.trim().lowercase()
    val filtered = remember(items, selectedCategory, q) {
        items.filter { item ->
            val catOk = selectedCategory == "ALL" || item.category.ifBlank { "其他" } == selectedCategory
            val qOk = q.isEmpty() ||
                item.nameZh.lowercase().contains(q) ||
                item.nameEn.lowercase().contains(q) ||
                item.note.lowercase().contains(q) ||
                item.category.lowercase().contains(q)
            catOk && qOk
        }
    }

    Column(modifier = Modifier.fillMaxSize()) {
        if (items.isEmpty()) {
            Box(
                modifier = Modifier
                    .fillMaxSize()
                    .padding(16.dp),
                contentAlignment = Alignment.Center
            ) {
                Surface(
                    color = SurfaceCard,
                    shape = RoundedCornerShape(12.dp),
                    border = BorderStroke(1.dp, BorderInk),
                    modifier = Modifier.fillMaxWidth()
                ) {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(20.dp),
                        horizontalAlignment = Alignment.CenterHorizontally,
                        verticalArrangement = Arrangement.spacedBy(10.dp)
                    ) {
                        Icon(
                            imageVector = Icons.Filled.FavoriteBorder,
                            contentDescription = null,
                            tint = OrokinGold,
                            modifier = Modifier.size(36.dp)
                        )
                        Text(
                            text = tr("愿望单还是空的", "Your Wishlist is Empty"),
                            style = MaterialTheme.typography.titleMedium,
                            color = TextPrimary,
                            fontWeight = FontWeight.Bold
                        )
                        Text(
                            text = tr(
                                "在「图鉴」「遗物」「虚空商人」或「查价」中点击 ♡ 即可收藏心仪物品，并可设置目标白金价与一键查价。",
                                "Tap ♡ in Codex, Relics, Baro Ki'Teer, or Price Search to save items, set target platinum prices, and jump to live prices."
                            ),
                            style = MaterialTheme.typography.bodySmall,
                            color = TextSecondary
                        )
                    }
                }
            }
            return
        }

        if (isCompactHeight) {
            Box(modifier = Modifier.padding(horizontal = 10.dp)) {
                WishlistSearchAndCategoryBar(
                    searchQuery = searchQuery,
                    onSearchChange = { searchQuery = it },
                    categories = categories,
                    items = items,
                    selectedCategory = selectedCategory,
                    onSelectCategory = { selectedCategory = it },
                    chipMinHeight = chipMinHeight,
                    inBottomDock = false
                )
            }
        }

        Column(
            modifier = Modifier
                .weight(1f)
                .fillMaxWidth()
                .padding(horizontal = 10.dp)
        ) {
            Row(
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(start = 2.dp, end = 2.dp, top = 4.dp, bottom = 4.dp),
                horizontalArrangement = Arrangement.SpaceBetween,
                verticalAlignment = Alignment.CenterVertically
            ) {
                Text(
                    text = tr(
                        "愿望单：${filtered.size} / ${items.size} 项",
                        "Wishlist: ${filtered.size} / ${items.size} items"
                    ),
                    style = MaterialTheme.typography.labelSmall,
                    color = TextSecondary,
                    maxLines = 1,
                    overflow = TextOverflow.Ellipsis
                )
            }

            LazyColumn(
                modifier = Modifier.weight(1f),
                verticalArrangement = Arrangement.spacedBy(if (isCompactHeight) 6.dp else 8.dp),
                contentPadding = PaddingValues(bottom = 10.dp)
            ) {
                items(filtered, key = { it.id }) { item ->
                    val primaryName = if (isEn) item.nameEn.ifBlank { item.nameZh } else item.nameZh.ifBlank { item.nameEn }
                    val secondaryName = if (isEn) item.nameZh else item.nameEn
                    val isCopied = copiedId == item.id

                    Surface(
                        color = SurfaceCard,
                        shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, BorderInk),
                        modifier = Modifier.fillMaxWidth()
                    ) {
                        Column(
                            modifier = Modifier
                                .fillMaxWidth()
                                .padding(horizontal = 12.dp, vertical = cardVertPad),
                            verticalArrangement = Arrangement.spacedBy(8.dp)
                        ) {
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(8.dp)
                            ) {
                                Column(modifier = Modifier.weight(1f)) {
                                    Row(
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(6.dp)
                                    ) {
                                        Text(
                                            text = primaryName,
                                            style = MaterialTheme.typography.titleSmall,
                                            color = TextPrimary,
                                            fontWeight = FontWeight.Bold,
                                            modifier = Modifier.weight(1f, fill = false)
                                        )
                                        if (item.category.isNotBlank()) {
                                            CodexBadge(
                                                text = wishlistCategoryLabel(item.category),
                                                bg = SurfaceElevated,
                                                fg = VoidCyan
                                            )
                                        }
                                    }
                                    if (secondaryName.isNotBlank() && secondaryName != primaryName) {
                                        Text(
                                            text = secondaryName,
                                            style = MaterialTheme.typography.labelSmall,
                                            color = TextSecondary,
                                            maxLines = 1,
                                            overflow = TextOverflow.Ellipsis
                                        )
                                    }
                                    if (item.note.isNotBlank()) {
                                        Text(
                                            text = item.note,
                                            style = MaterialTheme.typography.bodySmall,
                                            color = TextSecondary
                                        )
                                    }
                                }

                                // Target plat pill (tap to edit)
                                Surface(
                                    color = if (item.targetPlat != null) OrokinGold.copy(alpha = 0.16f) else SurfaceElevated,
                                    shape = RoundedCornerShape(8.dp),
                                    border = BorderStroke(
                                        1.dp,
                                        if (item.targetPlat != null) OrokinGold else BorderInk
                                    ),
                                    modifier = Modifier
                                        .heightIn(min = 30.dp)
                                        .clickable {
                                            editingItem = item
                                            platInputText = item.targetPlat?.toString() ?: ""
                                        }
                                ) {
                                    Row(
                                        modifier = Modifier.padding(horizontal = 8.dp, vertical = 4.dp),
                                        verticalAlignment = Alignment.CenterVertically,
                                        horizontalArrangement = Arrangement.spacedBy(4.dp)
                                    ) {
                                        Icon(
                                            imageVector = Icons.Filled.Edit,
                                            contentDescription = tr("设置目标价", "Set Target Plat"),
                                            tint = if (item.targetPlat != null) OrokinGold else TextSecondary,
                                            modifier = Modifier.size(13.dp)
                                        )
                                        Text(
                                            text = if (item.targetPlat != null) {
                                                tr("目标 ≤ ${item.targetPlat}p", "Target ≤ ${item.targetPlat}p")
                                            } else {
                                                tr("目标价", "Target")
                                            },
                                            style = MaterialTheme.typography.labelSmall,
                                            color = if (item.targetPlat != null) OrokinGold else TextSecondary,
                                            fontWeight = FontWeight.SemiBold,
                                            maxLines = 1,
                                            softWrap = false
                                        )
                                    }
                                }
                            }

                            // Action buttons row
                            Row(
                                modifier = Modifier.fillMaxWidth(),
                                horizontalArrangement = Arrangement.spacedBy(8.dp),
                                verticalAlignment = Alignment.CenterVertically
                            ) {
                                Button(
                                    onClick = {
                                        onJumpToPriceSearch(item.nameZh.ifBlank { item.nameEn })
                                    },
                                    modifier = Modifier
                                        .weight(1f)
                                        .heightIn(min = 34.dp),
                                    shape = RoundedCornerShape(8.dp),
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                    colors = ButtonDefaults.buttonColors(
                                        containerColor = OrokinGold,
                                        contentColor = OnAccentText
                                    )
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.Search,
                                        contentDescription = null,
                                        modifier = Modifier.size(16.dp)
                                    )
                                    Spacer(Modifier.width(4.dp))
                                    Text(
                                        text = tr("查价", "Price"),
                                        style = MaterialTheme.typography.labelMedium,
                                        fontWeight = FontWeight.Bold,
                                        maxLines = 1,
                                        softWrap = false
                                    )
                                }

                                OutlinedButton(
                                    onClick = {
                                        clipboard.setText(AnnotatedString(primaryName))
                                        copiedId = item.id
                                    },
                                    modifier = Modifier.heightIn(min = 34.dp),
                                    shape = RoundedCornerShape(8.dp),
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                    border = BorderStroke(1.dp, BorderInk)
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.ContentCopy,
                                        contentDescription = null,
                                        tint = if (isCopied) EmeraldOk else TextPrimary,
                                        modifier = Modifier.size(15.dp)
                                    )
                                    Spacer(Modifier.width(4.dp))
                                    Text(
                                        text = if (isCopied) tr("已复制", "Copied") else tr("复制", "Copy"),
                                        style = MaterialTheme.typography.labelMedium,
                                        color = if (isCopied) EmeraldOk else TextPrimary,
                                        maxLines = 1,
                                        softWrap = false
                                    )
                                }

                                OutlinedButton(
                                    onClick = { wishlistStore.remove(item.id) },
                                    modifier = Modifier.heightIn(min = 34.dp),
                                    shape = RoundedCornerShape(8.dp),
                                    contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp),
                                    border = BorderStroke(1.dp, CrimsonAlert.copy(alpha = 0.6f))
                                ) {
                                    Icon(
                                        imageVector = Icons.Filled.DeleteOutline,
                                        contentDescription = tr("移除", "Remove"),
                                        tint = CrimsonAlert,
                                        modifier = Modifier.size(16.dp)
                                    )
                                }
                            }
                        }
                    }
                }
            }
        }

        if (!isCompactHeight) {
            HorizontalDivider(color = BorderInk, thickness = 1.dp)
            Surface(
                color = SurfaceCard,
                modifier = Modifier.fillMaxWidth()
            ) {
                WishlistSearchAndCategoryBar(
                    searchQuery = searchQuery,
                    onSearchChange = { searchQuery = it },
                    categories = categories,
                    items = items,
                    selectedCategory = selectedCategory,
                    onSelectCategory = { selectedCategory = it },
                    chipMinHeight = chipMinHeight,
                    inBottomDock = true
                )
            }
        }
    }

    // Target platinum price edit dialog
    editingItem?.let { target ->
        AlertDialog(
            onDismissRequest = { editingItem = null },
            containerColor = SurfaceCard,
            titleContentColor = TextPrimary,
            textContentColor = TextPrimary,
            title = {
                Text(
                    text = tr("设置目标白金价", "Set Target Platinum"),
                    style = MaterialTheme.typography.titleMedium,
                    fontWeight = FontWeight.Bold
                )
            },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(8.dp)) {
                    Text(
                        text = if (isEn) target.nameEn.ifBlank { target.nameZh } else target.nameZh.ifBlank { target.nameEn },
                        style = MaterialTheme.typography.bodyMedium,
                        color = OrokinGold,
                        fontWeight = FontWeight.SemiBold
                    )
                    OutlinedTextField(
                        value = platInputText,
                        onValueChange = { raw ->
                            platInputText = raw.filter { it.isDigit() }.take(6)
                        },
                        singleLine = true,
                        keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number),
                        label = {
                            Text(
                                text = tr("目标白金（留空清除）", "Target Platinum (blank to clear)"),
                                style = MaterialTheme.typography.labelMedium
                            )
                        },
                        suffix = { Text("p", color = TextSecondary) },
                        colors = OutlinedTextFieldDefaults.colors(
                            focusedBorderColor = OrokinGold,
                            unfocusedBorderColor = BorderInk,
                            focusedTextColor = TextPrimary,
                            unfocusedTextColor = TextPrimary
                        )
                    )
                }
            },
            confirmButton = {
                Button(
                    onClick = {
                        val parsed = platInputText.trim().toIntOrNull()?.takeIf { it > 0 }
                        wishlistStore.updateTargetPlat(target.id, parsed)
                        editingItem = null
                    },
                    colors = ButtonDefaults.buttonColors(
                        containerColor = OrokinGold,
                        contentColor = OnAccentText
                    )
                ) {
                    Text(tr("保存", "Save"), fontWeight = FontWeight.Bold)
                }
            },
            dismissButton = {
                TextButton(onClick = { editingItem = null }) {
                    Text(tr("取消", "Cancel"), color = TextSecondary)
                }
            }
        )
    }
}

@Composable
private fun WishlistSearchAndCategoryBar(
    searchQuery: String,
    onSearchChange: (String) -> Unit,
    categories: List<String>,
    items: List<WishlistItem>,
    selectedCategory: String,
    onSelectCategory: (String) -> Unit,
    chipMinHeight: androidx.compose.ui.unit.Dp,
    inBottomDock: Boolean
) {
    Column(
        modifier = Modifier
            .fillMaxWidth()
            .padding(
                horizontal = if (inBottomDock) 10.dp else 0.dp,
                vertical = if (inBottomDock) 6.dp else 0.dp
            ),
        verticalArrangement = Arrangement.spacedBy(4.dp)
    ) {
        if (!inBottomDock) {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = onSearchChange,
                singleLine = true,
                textStyle = MaterialTheme.typography.bodySmall,
                modifier = Modifier
                    .fillMaxWidth()
                    .padding(top = 6.dp)
                    .heightIn(min = 44.dp),
                placeholder = {
                    Text(
                        text = tr("搜索愿望单物品（中/英）…", "Search wishlist items (ZH/EN)…"),
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                },
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Filled.Search,
                        contentDescription = null,
                        tint = TextSecondary,
                        modifier = Modifier.size(18.dp)
                    )
                },
                trailingIcon = {
                    if (searchQuery.isNotEmpty()) {
                        IconButton(onClick = { onSearchChange("") }) {
                            Icon(
                                imageVector = Icons.Filled.Clear,
                                contentDescription = tr("清空", "Clear"),
                                tint = TextSecondary,
                                modifier = Modifier.size(18.dp)
                            )
                        }
                    }
                },
                colors = OutlinedTextFieldDefaults.colors(
                    focusedContainerColor = SurfaceCard,
                    unfocusedContainerColor = SurfaceCard,
                    focusedBorderColor = OrokinGold,
                    unfocusedBorderColor = BorderInk,
                    focusedTextColor = TextPrimary,
                    unfocusedTextColor = TextPrimary
                ),
                shape = RoundedCornerShape(8.dp)
            )
        }

        // Category filter chips (single-line horizontal scroll)
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .horizontalScroll(rememberScrollState()),
            horizontalArrangement = Arrangement.spacedBy(6.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            categories.forEach { cat ->
                val selected = selectedCategory == cat
                val count = if (cat == "ALL") items.size else items.count { it.category.ifBlank { "其他" } == cat }
                val label = if (cat == "ALL") {
                    tr("全部 ($count)", "All ($count)")
                } else {
                    "${wishlistCategoryLabel(cat)} ($count)"
                }
                FilterChip(
                    selected = selected,
                    onClick = { onSelectCategory(cat) },
                    modifier = Modifier.heightIn(min = chipMinHeight),
                    label = {
                        Text(
                            text = label,
                            style = MaterialTheme.typography.labelMedium,
                            maxLines = 1,
                            softWrap = false
                        )
                    },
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
                        selectedBorderColor = OrokinGold,
                        borderWidth = 1.dp,
                        selectedBorderWidth = 1.dp
                    )
                )
            }
        }

        if (inBottomDock) {
            OutlinedTextField(
                value = searchQuery,
                onValueChange = onSearchChange,
                singleLine = true,
                textStyle = MaterialTheme.typography.bodySmall,
                modifier = Modifier
                    .fillMaxWidth()
                    .heightIn(min = 44.dp),
                placeholder = {
                    Text(
                        text = tr("搜索愿望单物品（中/英）…", "Search wishlist items (ZH/EN)…"),
                        style = MaterialTheme.typography.bodySmall,
                        color = TextSecondary,
                        maxLines = 1,
                        overflow = TextOverflow.Ellipsis
                    )
                },
                leadingIcon = {
                    Icon(
                        imageVector = Icons.Filled.Search,
                        contentDescription = null,
                        tint = TextSecondary,
                        modifier = Modifier.size(18.dp)
                    )
                },
                trailingIcon = {
                    if (searchQuery.isNotEmpty()) {
                        IconButton(onClick = { onSearchChange("") }) {
                            Icon(
                                imageVector = Icons.Filled.Clear,
                                contentDescription = tr("清空", "Clear"),
                                tint = TextSecondary,
                                modifier = Modifier.size(18.dp)
                            )
                        }
                    }
                },
                colors = OutlinedTextFieldDefaults.colors(
                    focusedContainerColor = SurfaceElevated,
                    unfocusedContainerColor = SurfaceElevated,
                    focusedBorderColor = OrokinGold,
                    unfocusedBorderColor = BorderInk,
                    focusedTextColor = TextPrimary,
                    unfocusedTextColor = TextPrimary
                ),
                shape = RoundedCornerShape(8.dp)
            )
        }
    }
}

private fun wishlistCategoryLabel(cat: String): String = when (cat.lowercase()) {
    "材料", "resource", "resources" -> tr("材料", "Resources")
    "mod", "mods" -> "Mod"
    "战甲", "warframe", "warframes" -> tr("战甲", "Warframes")
    "武器", "weapon", "weapons" -> tr("武器", "Weapons")
    "同伴", "companion", "companions" -> tr("同伴", "Companions")
    "赋能", "arcane", "arcanes" -> tr("赋能", "Arcanes")
    "遗物", "relic", "relics" -> tr("遗物", "Relics")
    "部件", "part", "parts" -> tr("部件", "Parts")
    "虚空商人", "baro" -> tr("虚空商人", "Baro")
    "挂单", "order", "orders" -> tr("挂单", "Orders")
    "挂单·出售" -> tr("挂单·出售", "Order · Sell")
    "挂单·求购" -> tr("挂单·求购", "Order · Buy")
    "交易查价" -> tr("交易查价", "Price Check")
    "其他", "other" -> tr("其他", "Other")
    else -> cat.ifBlank { tr("其他", "Other") }
}
