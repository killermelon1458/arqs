plugins { kotlin("jvm") version "2.2.10" }
repositories { mavenCentral() }
dependencies {
    testImplementation("us.voidpoint.arqs:arqs-kotlin:0.1.1")
    testImplementation(kotlin("test-junit5"))
    testImplementation("org.junit.jupiter:junit-jupiter:5.11.4")
    testRuntimeOnly("org.junit.platform:junit-platform-launcher:1.11.4")
    testImplementation("com.squareup.okhttp3:mockwebserver:4.12.0")
    testImplementation("com.squareup.okhttp3:okhttp-tls:4.12.0")
}
val evidence = layout.projectDirectory.dir("../evidence")
tasks.test {
    useJUnitPlatform { excludeTags("desired") }
    systemProperty("audit.evidence", evidence.file("kotlin_observations.json").asFile.path)
    outputs.upToDateWhen { false }
    testLogging { events("passed", "failed", "skipped"); showStandardStreams = true }
}
tasks.register<Test>("desiredSecurityTest") {
    testClassesDirs = sourceSets.test.get().output.classesDirs
    classpath = sourceSets.test.get().runtimeClasspath
    useJUnitPlatform { includeTags("desired") }
    outputs.upToDateWhen { false }
}
tasks.register<JavaExec>("maximumInbox") {
    dependsOn(tasks.testClasses)
    classpath = sourceSets.test.get().runtimeClasspath
    mainClass.set("us.voidpoint.arqs.audit.MaximumInboxKt")
    maxHeapSize = "512m"
}
