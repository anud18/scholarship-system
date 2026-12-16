// TypeScript 7 resolves side-effect imports by default (TS2882); bundlers
// handle these stylesheets, so they carry no types.
declare module "*.css";
