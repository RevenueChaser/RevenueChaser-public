pluginManagement {
    repositories {
        google()
        // Google's own mirror of Maven Central, asked first: Central answers CI's shared addresses with 429 at times
        // (24 Dec 2026). What the mirror does not hold still comes from Central.
        maven("https://maven-central.storage-download.googleapis.com/maven2/")
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        maven("https://maven-central.storage-download.googleapis.com/maven2/")
        mavenCentral()
    }
}
rootProject.name = "revenuechaser-android"
include(":app")
