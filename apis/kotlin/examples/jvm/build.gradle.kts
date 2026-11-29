plugins { kotlin("jvm") version "2.2.10"; application }
repositories { mavenCentral() }
dependencies { implementation("us.voidpoint.arqs:arqs-kotlin:0.1.1") }
application { mainClass.set("MainKt") }
