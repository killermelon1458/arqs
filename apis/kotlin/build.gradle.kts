import org.jetbrains.kotlin.gradle.dsl.JvmTarget
plugins {
    kotlin("jvm") version "2.2.10"
    kotlin("plugin.serialization") version "2.2.10"
    `java-library`
    `maven-publish`
}
group = "us.voidpoint.arqs"
version = "0.1.1"
repositories { mavenCentral() }
dependencyLocking { lockAllConfigurations() }
kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_1_8) } }
java {
    sourceCompatibility = JavaVersion.VERSION_1_8
    targetCompatibility = JavaVersion.VERSION_1_8
    withSourcesJar()
    withJavadocJar()
}
dependencies {
    api("org.jetbrains.kotlinx:kotlinx-coroutines-core:1.10.2")
    api("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    implementation("com.squareup.okhttp3:okhttp:4.12.0")
    testImplementation(kotlin("test-junit5"))
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.4")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher:1.11.4")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation("com.squareup.okhttp3:okhttp-tls:4.12.0")
}
tasks.test {
    useJUnitPlatform { excludeTags("integration", "live") }
}
fun integrationTask(taskName: String, tag: String) = tasks.register<Test>(taskName) {
    testClassesDirs = sourceSets.test.get().output.classesDirs
    classpath = sourceSets.test.get().runtimeClasspath
    useJUnitPlatform { includeTags(tag) }
    outputs.upToDateWhen { false }
}
integrationTask("integrationTest", "integration")
integrationTask("liveTest", "live")
tasks.named<Jar>("javadocJar") { from("README.md", "PARITY.md") }
tasks.withType<AbstractArchiveTask>().configureEach {
    isPreserveFileTimestamps = false
    isReproducibleFileOrder = true
}
publishing { publications { create<MavenPublication>("library") {
    from(components["java"])
    pom { licenses { license { name.set("Apache-2.0"); url.set("https://www.apache.org/licenses/LICENSE-2.0.txt") } } }
} }
    repositories { maven { name = "localBuild"; url = uri(layout.buildDirectory.dir("repository")) } }
}

// Produce a local Maven layout through ordinary build/copy tasks; no publication.
tasks.register<Sync>("localMavenRepository") {
    dependsOn("jar", "sourcesJar", "javadocJar", "generatePomFileForLibraryPublication", "generateMetadataFileForLibraryPublication")
    into(layout.buildDirectory.dir("repository/us/voidpoint/arqs/arqs-kotlin/$version"))
    from(tasks.named("jar"))
    from(tasks.named("sourcesJar"))
    from(tasks.named("javadocJar"))
    from(layout.buildDirectory.file("publications/library/pom-default.xml")) { rename { "arqs-kotlin-$version.pom" } }
    from(layout.buildDirectory.file("publications/library/module.json")) { rename { "arqs-kotlin-$version.module" } }
}
tasks.register("prepareLocalMavenRepository") {
    dependsOn("localMavenRepository", ":arqs-conventions-kotlin:localMavenRepository")
}
