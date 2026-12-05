package com.aiva.app

import android.app.Application
import androidx.lifecycle.DefaultLifecycleObserver
import androidx.lifecycle.LifecycleOwner
import androidx.lifecycle.ProcessLifecycleOwner
import coil.ImageLoader
import coil.ImageLoaderFactory
import com.aiva.app.data.ws.DeviceWebSocketManager
import dagger.hilt.android.HiltAndroidApp
import javax.inject.Inject

@HiltAndroidApp
class AivaApplication : Application(), ImageLoaderFactory {

    @Inject lateinit var wsManager: DeviceWebSocketManager
    @Inject lateinit var imageLoader: ImageLoader

    override fun onCreate() {
        super.onCreate()
        ProcessLifecycleOwner.get().lifecycle.addObserver(object : DefaultLifecycleObserver {
            override fun onStart(owner: LifecycleOwner) {
                wsManager.start()
            }

            override fun onStop(owner: LifecycleOwner) {
                wsManager.stop()
            }
        })
    }

    override fun newImageLoader(): ImageLoader = imageLoader
}
