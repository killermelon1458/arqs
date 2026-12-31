import org.jetbrains.kotlin.gradle.dsl.JvmTarget
plugins {
    kotlin("jvm")
    `java-library`
    `maven-publish`
}
group = "us.voidpoint.arqs"
version = "0.1.0"
base { archivesName.set("arqs-conventions-kotlin") }
repositories { mavenCentral() }
dependencyLocking { lockAllConfigurations() }
kotlin { compilerOptions { jvmTarget.set(JvmTarget.JVM_1_8) } }
java {
    sourceCompatibility = JavaVersion.VERSION_1_8
    targetCompatibility = JavaVersion.VERSION_1_8
    withSourcesJar()
}
dependencies {
    api("org.jetbrains.kotlinx:kotlinx-serialization-json:1.9.0")
    testImplementation(kotlin("test-junit5"))
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.4")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher:1.11.4")
    // Integration is test-only: neither production module depends on the other.
    testImplementation(project(":"))
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
}
tasks.test { useJUnitPlatform { excludeTags("python") } }
tasks.register<Test>("pythonInteropTest") {
    testClassesDirs = sourceSets.test.get().output.classesDirs
    classpath = sourceSets.test.get().runtimeClasspath
    useJUnitPlatform { includeTags("python") }
    outputs.upToDateWhen { false }
}
tasks.withType<AbstractArchiveTask>().configureEach {
    isPreserveFileTimestamps = false
    isReproducibleFileOrder = true
}
// Build an offline-copyable Maven layout without invoking a publication task.
// It contains both modules and metadata, not a fat JAR or remote publication.
tasks.register<Sync>("localMavenRepository") {
    dependsOn("jar", "sourcesJar", "generatePomFileForLibraryPublication", "generateMetadataFileForLibraryPublication")
    into(rootProject.layout.buildDirectory.dir("repository/us/voidpoint/arqs/arqs-conventions-kotlin/$version"))
    from(tasks.named("jar"))
    from(tasks.named("sourcesJar"))
    from(layout.buildDirectory.file("publications/library/pom-default.xml")) { rename { "arqs-conventions-kotlin-$version.pom" } }
    from(layout.buildDirectory.file("publications/library/module.json")) { rename { "arqs-conventions-kotlin-$version.module" } }
}
publishing { publications {
    create<MavenPublication>("library") { artifactId = "arqs-conventions-kotlin"; from(components["java"])
        pom { licenses { license { name.set("Apache-2.0"); url.set("https://www.apache.org/licenses/LICENSE-2.0.txt") } } }
    }
} }
