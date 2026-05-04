// SPDX-License-Identifier: MIT
pragma solidity ^0.8.0;

contract FishBatchRegistry {
    struct BatchRecord {
        string batchId;
        string batchHash;
        uint256 timestamp;
    }

    mapping(string => BatchRecord) public batches;
    string[] public allBatchIds;

    event BatchStored(string batchId, string batchHash, uint256 timestamp);

    function storeBatchHash(string memory batchId, string memory batchHash) public {
        batches[batchId] = BatchRecord(batchId, batchHash, block.timestamp);
        allBatchIds.push(batchId);
        emit BatchStored(batchId, batchHash, block.timestamp);
    }

    function getBatchHash(string memory batchId) public view returns (string memory) {
        return batches[batchId].batchHash;
    }

    function getAllBatchIds() public view returns (string[] memory) {
        return allBatchIds;
    }
}
