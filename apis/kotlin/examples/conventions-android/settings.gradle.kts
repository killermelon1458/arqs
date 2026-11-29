pluginManagement { repositories { google(); mavenCentral(); gradlePluginPortal() } }
val arqsRepository = providers.gradleProperty("arqsRepository").orNull
dependencyResolutionManagement {
    repositories {
        if (arqsRepository != null) maven {
            url = uri(arqsRepository)
            content { includeGroup("us.voidpoint.arqs") }
        }
        google()
        mavenCentral()
    }
}
rootProject.name = "arqs-library-consumer-smoke"
// With -ParqsRepository=/absolute/path/to/repository this consumes only the
// compiled Maven artifact and its transitive dependencies, never source substitution.
if (arqsRepository == null) includeBuild("../..")
