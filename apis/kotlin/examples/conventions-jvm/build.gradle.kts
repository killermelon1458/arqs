plugins { kotlin("jvm") version "2.2.10"; application }
val consumerMode = providers.gradleProperty("arqsModules").getOrElse("both")
require(consumerMode in setOf("transport", "conventions", "both"))
kotlin {
    sourceSets.named("main") { kotlin.setSrcDirs(listOf("src/$consumerMode/kotlin")) }
    compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_1_8) }
}
java { sourceCompatibility = JavaVersion.VERSION_1_8; targetCompatibility = JavaVersion.VERSION_1_8 }
dependencies {
    if (consumerMode != "conventions") implementation("us.voidpoint.arqs:arqs-kotlin:0.1.0")
    if (consumerMode != "transport") implementation("us.voidpoint.arqs:arqs-conventions-kotlin:0.1.0")
}
application { mainClass.set("MainKt") }
