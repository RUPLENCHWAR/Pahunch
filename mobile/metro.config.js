// Lets Metro bundle the shared ../contracts package that lives outside this app folder.
const path = require("path");
const { getDefaultConfig } = require("expo/metro-config");

const config = getDefaultConfig(__dirname);
config.watchFolders = [path.resolve(__dirname, "../contracts")];

module.exports = config;
