package io.aadhi.core

import java.io.File
import java.nio.file.Files
import java.nio.file.StandardCopyOption.ATOMIC_MOVE
import java.nio.file.StandardCopyOption.REPLACE_EXISTING

interface Store {
    fun read(name: String): String?
    fun write(name: String, value: String)
    fun delete(name: String)
}

class FileStore(private val directory: File) : Store {
    init { directory.mkdirs() }

    @Synchronized override fun read(name: String): String? = file(name).takeIf { it.exists() }?.readText()

    /** Writes to a temporary file first, so a power cut cannot leave half a file. */
    @Synchronized override fun write(name: String, value: String) {
        val temporary = File(directory, "$name.tmp")
        temporary.outputStream().use { it.write(value.toByteArray()); it.fd.sync() }
        Files.move(temporary.toPath(), file(name).toPath(), ATOMIC_MOVE, REPLACE_EXISTING)
    }

    @Synchronized override fun delete(name: String) { file(name).delete() }

    private fun file(name: String) = File(directory, "$name.json")
}

class MapStore : Store {
    private val values = mutableMapOf<String, String>()
    override fun read(name: String) = values[name]
    override fun write(name: String, value: String) { values[name] = value }
    override fun delete(name: String) { values.remove(name) }
}
