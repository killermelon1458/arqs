plugins {
    id("com.android.application") version "8.13.2"
    kotlin("android") version "2.2.10"
}
val consumerMode = providers.gradleProperty("arqsModules").getOrElse("both")
require(consumerMode in setOf("transport", "conventions", "both"))
android {
    namespace = "us.voidpoint.arqs.consumer"
    compileSdk { version = release(36) { minorApiLevel = 1 } }
    defaultConfig {
        applicationId = "us.voidpoint.arqs.consumer.$consumerMode"
        minSdk = 26
        targetSdk = 36
        versionCode = 1
        versionName = "1.0"
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_1_8
        targetCompatibility = JavaVersion.VERSION_1_8
    }
    sourceSets.getByName("androidTest").java.setSrcDirs(listOf("src/${consumerMode}AndroidTest/kotlin"))
}
kotlin { compilerOptions { jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_1_8) } }
dependencies {
    if (consumerMode != "conventions") {
        implementation("us.voidpoint.arqs:arqs-kotlin:0.1.1")
        androidTestImplementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.10.2")
    }
    if (consumerMode != "transport") implementation("us.voidpoint.arqs:arqs-conventions-kotlin:0.1.0")
    androidTestImplementation("androidx.test:runner:1.6.2")
    androidTestImplementation("androidx.test.ext:junit:1.2.1")
}
