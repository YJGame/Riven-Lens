package com.yjgame.rivenlens

import android.app.Application
import com.yjgame.rivenlens.core.ArbitrationClient
import com.yjgame.rivenlens.core.BuildOptimizer
import com.yjgame.rivenlens.core.PrimePriceMatcher
import com.yjgame.rivenlens.core.RivenEvaluator
import com.yjgame.rivenlens.core.WmOrdersClient
import com.yjgame.rivenlens.data.AssetDataStore
import com.yjgame.rivenlens.data.PrefsStore

class RivenLensApp : Application() {
    lateinit var assetStore: AssetDataStore
        private set
    lateinit var prefsStore: PrefsStore
        private set
    lateinit var rivenEvaluator: RivenEvaluator
        private set
    lateinit var primeMatcher: PrimePriceMatcher
        private set
    lateinit var buildOptimizer: BuildOptimizer
        private set
    lateinit var arbitrationClient: ArbitrationClient
        private set
    lateinit var wmOrdersClient: WmOrdersClient
        private set

    override fun onCreate() {
        super.onCreate()
        assetStore = AssetDataStore.getInstance(this)
        prefsStore = PrefsStore(this)
        rivenEvaluator = RivenEvaluator(assetStore)
        primeMatcher = PrimePriceMatcher(assetStore)
        buildOptimizer = BuildOptimizer(assetStore)
        arbitrationClient = ArbitrationClient(assetStore)
        wmOrdersClient = WmOrdersClient(assetStore)
    }
}
