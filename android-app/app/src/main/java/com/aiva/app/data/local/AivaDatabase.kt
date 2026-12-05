package com.aiva.app.data.local

import androidx.room.Dao
import androidx.room.Database
import androidx.room.Entity
import androidx.room.Insert
import androidx.room.OnConflictStrategy
import androidx.room.PrimaryKey
import androidx.room.Query
import androidx.room.RoomDatabase
import kotlinx.coroutines.flow.Flow

@Entity(tableName = "chat_messages")
data class ChatMessageEntity(
    @PrimaryKey val id: String,
    val userId: String,
    val role: String, // "user" | "assistant"
    val content: String,
    val toolsJson: String = "[]",
    val artifactsJson: String = "[]",
    val screenshotBase64: String? = null,
    val createdAt: Long = System.currentTimeMillis()
)

@Entity(tableName = "devices")
data class DeviceEntity(
    @PrimaryKey val id: String,
    val userId: String,
    val name: String,
    val platform: String,
    val status: String,
    val isOnline: Boolean,
    val approved: Boolean,
    val locked: Boolean?,
    val batteryPercent: Int?,
    val batteryCharging: Boolean?,
    val capabilitiesJson: String,
    val lastSeen: Double
)

@Entity(tableName = "discovery_items")
data class DiscoveryItemEntity(
    @PrimaryKey val id: String,
    val userId: String,
    val kind: String,
    val title: String,
    val summary: String,
    val rule: String,
    val sourceUrl: String,
    val status: String,
    val pinned: Boolean
)

@Dao
interface ChatMessageDao {
    @Query("SELECT * FROM chat_messages WHERE userId = :userId ORDER BY createdAt ASC")
    fun observeForUser(userId: String): Flow<List<ChatMessageEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(items: List<ChatMessageEntity>)

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsert(item: ChatMessageEntity)

    @Query("DELETE FROM chat_messages WHERE userId = :userId")
    suspend fun clearForUser(userId: String)

    @Query("DELETE FROM chat_messages")
    suspend fun clearAll()
}

@Dao
interface DeviceDao {
    @Query("SELECT * FROM devices WHERE userId = :userId ORDER BY isOnline DESC, lastSeen DESC")
    fun observeForUser(userId: String): Flow<List<DeviceEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(items: List<DeviceEntity>)

    @Query("DELETE FROM devices WHERE userId = :userId")
    suspend fun clearForUser(userId: String)

    @Query("DELETE FROM devices")
    suspend fun clearAll()
}

@Dao
interface DiscoveryDao {
    @Query("SELECT * FROM discovery_items WHERE userId = :userId ORDER BY pinned DESC")
    fun observeForUser(userId: String): Flow<List<DiscoveryItemEntity>>

    @Insert(onConflict = OnConflictStrategy.REPLACE)
    suspend fun upsertAll(items: List<DiscoveryItemEntity>)

    @Query("DELETE FROM discovery_items WHERE userId = :userId")
    suspend fun clearForUser(userId: String)

    @Query("DELETE FROM discovery_items")
    suspend fun clearAll()
}

@Database(
    entities = [ChatMessageEntity::class, DeviceEntity::class, DiscoveryItemEntity::class],
    version = 1,
    exportSchema = false
)
abstract class AivaDatabase : RoomDatabase() {
    abstract fun chatDao(): ChatMessageDao
    abstract fun deviceDao(): DeviceDao
    abstract fun discoveryDao(): DiscoveryDao
}
