plugins { kotlin("jvm") version "2.2.10" }
repositories { mavenCentral() }
val baselineJar = providers.gradleProperty("baselineJar")
val patchedJar = providers.gradleProperty("patchedJar")
dependencies {
    compileOnly(files(baselineJar))
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.10.2")
    implementation("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    runtimeOnly(files(patchedJar))
    runtimeOnly("com.squareup.okhttp3:okhttp:4.12.0")
}
tasks.register<JavaExec>("runPatched") {
    dependsOn(tasks.classes)
    classpath = sourceSets.main.get().runtimeClasspath
    mainClass.set("MainKt")
}
