const FishBatchRegistry = artifacts.require("FishBatchRegistry");

module.exports = function (deployer) {
  deployer.deploy(FishBatchRegistry);
};
