pluginManagement { repositories { gradlePluginPortal(); mavenCentral() } }
val arqsRepository = providers.gradleProperty("arqsRepository").orNull
val pomOnly = providers.gradleProperty("arqsPomOnly").isPresent
dependencyResolutionManagement {
    repositories {
        if (arqsRepository != null) maven {
            url = uri(arqsRepository)
            content { includeGroup("us.voidpoint.arqs") }
            if (pomOnly) metadataSources { mavenPom(); artifact(); ignoreGradleMetadataRedirection() }
        }
        mavenCentral()
    }
}
rootProject.name = "arqs-library-jvm-consumer"
if (arqsRepository == null) includeBuild("../..")
